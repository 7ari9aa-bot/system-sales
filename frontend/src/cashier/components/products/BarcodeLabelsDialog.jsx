import { useState } from "react";
import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Switch } from "@/cashier/components/ui/switch";
import { resolveBarcodeFormat } from "@/cashier/components/ui-kit/BarcodeBars";
import { LabelCard, LabelPrintArea, PAPER_SIZES, labelPrintStyles, useLabelPrinting } from "@/cashier/components/labels/LabelPrintArea";
import { useShopName } from "@/cashier/lib/useShopName";
import { useBarcodeFormat } from "@/cashier/lib/useBarcodeFormat";
import { useOptionalLang } from "@/lib/i18n";
import { fmtInt } from "@/cashier/lib/format";

const FORMAT_LABEL = { code128: "Code-128", ean13: "EAN-13", upc_a: "UPC-A", qr: "QR" };

// ملصقات باركود المنتج من المحرر — نفس مسار طباعة صفحة الملصقات بالظبط
// (LabelPrintArea): كل الملصقات، مقاس ورق حقيقي، وصيغة باركود المحل (D-01/D-04/D-25).
export default function BarcodeLabelsDialog({ open, onOpenChange, rows = [], productName = "المنتج" }) {
  const shopName = useShopName();
  const format = useBarcodeFormat(open);
  const dir = useOptionalLang() === "en" ? "ltr" : "rtl";
  const [labelSize, setLabelSize] = useState("38x25");
  const [qty, setQty] = useState(1);
  const [showShop, setShowShop] = useState(true);
  const [showPrice, setShowPrice] = useState(true);
  const { printing, print } = useLabelPrinting();

  const perRow = Math.min(99, Math.max(1, Number(qty) || 1));
  const labels = rows.flatMap((row) =>
    Array.from({ length: perRow }, (_, i) => ({
      ...row,
      key: `${row.id}-${i}`,
      productName,
      barcode: row.barcode || row.sku || "",
    })),
  );
  const fallbackCount =
    format === "auto" ? 0 : labels.filter((l) => resolveBarcodeFormat(l.barcode, format) !== format).length;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-w-2xl">
        <style dangerouslySetInnerHTML={{ __html: labelPrintStyles(labelSize) }} />
        <DialogHeader>
          <DialogTitle className="font-heading text-base">طباعة ملصقات الباركود</DialogTitle>
          <DialogDescription>
            {productName} — {fmtInt(labels.length)} ملصقًا • اختر مقاس الملصق المتوافق مع طابعتك ثم اطبع
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-x-[3px] gap-y-[3px]">
          <div className="flex items-center gap-[3px]">
            <span className="text-xs font-semibold text-muted-foreground">مقاس الورق:</span>
            <div className="w-[190px]">
              <Select value={labelSize} onValueChange={setLabelSize}>
                <SelectTrigger className="h-9" aria-label="مقاس الملصق">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PAPER_SIZES.map((p) => (
                    <SelectItem key={p.key} value={p.key}>
                      {p.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <label className="flex items-center gap-[3px] text-xs font-semibold text-muted-foreground">
            ملصقات لكل تركيبة
            <input
              type="number"
              min={1}
              max={99}
              inputMode="numeric"
              value={qty}
              onChange={(e) => setQty(e.target.value)}
              aria-label="عدد الملصقات لكل تركيبة"
              className="num h-9 w-16 rounded-md border border-input bg-background px-2 text-center text-sm"
            />
          </label>
          <label className="flex min-h-9 items-center gap-[3px] text-xs font-medium">
            <Switch checked={showShop} onCheckedChange={setShowShop} />
            اسم المحل
          </label>
          <label className="flex min-h-9 items-center gap-[3px] text-xs font-medium">
            <Switch checked={showPrice} onCheckedChange={setShowPrice} />
            السعر
          </label>
          {format !== "auto" && <span className="text-xs text-muted-foreground">صيغة الباركود: {FORMAT_LABEL[format]}</span>}
        </div>

        {fallbackCount > 0 && (
          <p role="alert" className="num rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] font-semibold text-amber-800">
            {fmtInt(fallbackCount)} ملصقًا أكوادها لا تنفع بصيغة {FORMAT_LABEL[format]}، فستُطبع بصيغة Code-128 بدلًا منها.
          </p>
        )}

        <div className="max-h-[52vh] overflow-y-auto scroll-slim rounded-xl border border-dashed border-border bg-muted/30 p-3">
          <div className="grid grid-cols-2 gap-[3px] sm:grid-cols-3">
            {rows.map((row) => (
              <LabelCard
                key={row.id}
                label={{ ...row, productName, barcode: row.barcode || row.sku || "" }}
                shopName={shopName}
                showShop={showShop}
                showPrice={showPrice}
                format={format}
              />
            ))}
          </div>
          {perRow > 1 && (
            <p className="num mt-3 text-center text-[11px] text-muted-foreground">
              المعاينة تعرض ملصقًا واحدًا لكل تركيبة، وستُطبع {fmtInt(perRow)} نسخ من كل تركيبة ({fmtInt(labels.length)} ملصقًا).
            </p>
          )}
        </div>

        {printing && (
          <LabelPrintArea labels={labels} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} />
        )}

        <div className="flex gap-[3px]">
          <Button variant="outline" className="min-h-10 flex-1" onClick={() => onOpenChange(false)}>
            إغلاق
          </Button>
          <Button className="min-h-10 flex-1 gap-[3px] font-bold" disabled={labels.length === 0} onClick={print}>
            <Printer className="h-4 w-4" />
            طباعة {fmtInt(labels.length)} ملصق
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
