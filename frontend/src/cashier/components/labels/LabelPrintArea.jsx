import { useCallback, useEffect, useState } from "react";
import { flushSync } from "react-dom";
import BarcodeBars, { getBarcodeDisplayText } from "@/cashier/components/ui-kit/BarcodeBars";
import { fmtMoney } from "@/cashier/lib/format";

/**
 * The ONE label-printing path (deep-audit D-01/D-25).
 *
 * There used to be two: the product editor's dialog set a real `@page` size,
 * while the labels page only changed its preview grid columns and printed
 * the 60 labels it happened to render — a 200-label run silently lost 140
 * and the thermal size was fake. Both dialogs now render their preview from
 * `LabelCard` and print through this area: every label, at the paper size
 * the owner picked.
 */
/** Exact label geometry (mm). Preview cards use this aspect ratio so what
 *  the owner sees is the label's real shape; print CSS uses the mm. */
export const LABEL_GEOMETRY = {
  "38x25": { widthMm: 38, heightMm: 25 },
  "50x30": { widthMm: 50, heightMm: 30 },
  a4: { widthMm: 63, heightMm: 34 },
};

export const PAPER_SIZES = [
  { key: "38x25", label: "ملصق حراري ٣٨ × ٢٥ مم" },
  { key: "50x30", label: "ملصق حراري ٥٠ × ٣٠ مم" },
  { key: "a4", label: "ورق A4 — شبكة ملصقات" },
];

export function labelPrintStyles(paper) {
  const page = paper === "38x25" ? "38mm 25mm" : paper === "50x30" ? "50mm 30mm" : "A4 portrait";
  const item =
    paper === "38x25"
      ? "width: 38mm !important; height: 25mm !important; padding: 1.5mm !important; page-break-after: always !important; break-after: page !important;"
      : paper === "50x30"
        ? "width: 50mm !important; height: 30mm !important; padding: 2mm !important; page-break-after: always !important; break-after: page !important;"
        : "width: 63mm !important; height: 34mm !important; padding: 2.5mm !important; margin: 1.5mm !important; float: right !important;";
  return `
    @media print {
      @page { size: ${page}; margin: ${paper === "a4" ? "8mm" : "0"}; }
      body * { visibility: hidden !important; }
      #fihrist-label-print-area, #fihrist-label-print-area * { visibility: visible !important; }
      #fihrist-label-print-area {
        display: block !important;
        position: fixed !important;
        left: 0 !important;
        top: 0 !important;
        width: 100% !important;
        margin: 0 !important;
        padding: 0 !important;
        background: white !important;
      }
      .fihrist-label-item {
        box-sizing: border-box !important;
        overflow: hidden !important;
        page-break-inside: avoid !important;
        break-inside: avoid !important;
        ${item}
      }
    }
  `;
}

/**
 * Render-all-then-print: the full label set is only mounted while printing
 * (a 5,000-label run must not sit in the DOM behind the preview), and
 * `beforeprint` covers Ctrl+P as well as the print button.
 */
export function useLabelPrinting() {
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, []);
  const print = useCallback(() => {
    flushSync(() => setPrinting(true));
    window.print();
    // afterprint normally clears this; the timeout is for browsers that
    // return from print() without firing it.
    window.setTimeout(() => setPrinting(false), 1000);
  }, []);
  return { printing, print };
}

/** One label: shop, product, colour/size, barcode in the shop's format, price. */
export function LabelCard({ label, shopName, showShop = true, showPrice = true, format = "auto", className = "" }) {
  const code = label.barcode || label.sku || "";
  return (
    <div className={`fihrist-label-item flex flex-col justify-between rounded-md border border-[#DED8CD] bg-white p-2 text-black ${className}`}>
      <div>
        {showShop && <p className="truncate text-[11px] font-bold">{shopName}</p>}
        <p className="truncate text-[10px] text-[#555555]" title={label.productName}>{label.productName}</p>
        <p className="text-[10px] text-[#555555]">{[label.color, label.size].filter(Boolean).join(" / ") || "مقاس موحد"}</p>
      </div>
      <div className="my-1.5 flex justify-center">
        <BarcodeBars code={code} format={format} />
      </div>
      <p className="num text-center text-[10px] tracking-[1px]">{getBarcodeDisplayText(code, format)}</p>
      {showPrice && <p className="num mt-0.5 text-center text-[11px] font-bold">{fmtMoney(label.sellPrice)}</p>}
    </div>
  );
}

/** The print-only area: EVERY label, mounted only while printing. */
export function LabelPrintArea({ labels, shopName, showShop, showPrice, format }) {
  return (
    <div id="fihrist-label-print-area" className="hidden" aria-hidden="true">
      {labels.map((label) => (
        <LabelCard
          key={label.key ?? label.id}
          label={label}
          shopName={shopName}
          showShop={showShop}
          showPrice={showPrice}
          format={format}
        />
      ))}
    </div>
  );
}
