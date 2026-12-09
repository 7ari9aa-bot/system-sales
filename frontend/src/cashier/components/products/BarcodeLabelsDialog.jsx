import { useState } from "react";
import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import BarcodeBars, { getBarcodeDisplayText } from "@/cashier/components/ui-kit/BarcodeBars";
import { useShopName } from "@/cashier/lib/useShopName";
import { useBarcodeFormat } from "@/cashier/lib/useBarcodeFormat";
import { fmtMoney } from "@/cashier/lib/format";

// معاينة ملصقات الباركود بمقاسات ورق قياسية (طابعات حرارية 38×25 مم، 50×30 مم، وطابعات عادية A4).
export default function BarcodeLabelsDialog({ open, onOpenChange, rows = [], productName = "المنتج" }) {
  const shopName = useShopName();
  const barcodeFormat = useBarcodeFormat();
  const [labelSize, setLabelSize] = useState("38x25");

  function handlePrint() {
    window.print();
  }

  // قواعد @page المخصصة بحسب مقاس الورق المحدد
  const printStyles = `
    @media print {
      @page {
        size: ${labelSize === "38x25" ? "38mm 25mm" : labelSize === "50x30" ? "50mm 30mm" : "A4 portrait"};
        margin: ${labelSize === "a4" ? "8mm" : "0"};
      }
      body * {
        visibility: hidden !important;
      }
      #fihrist-barcode-print-area, #fihrist-barcode-print-area * {
        visibility: visible !important;
      }
      #fihrist-barcode-print-area {
        position: fixed !important;
        left: 0 !important;
        top: 0 !important;
        width: 100% !important;
        margin: 0 !important;
        padding: 0 !important;
        background: white !important;
      }
      .fihrist-barcode-label-item {
        box-sizing: border-box !important;
        page-break-inside: avoid !important;
        break-inside: avoid !important;
        ${
          labelSize === "38x25"
            ? "width: 38mm !important; height: 25mm !important; padding: 1.5mm !important; page-break-after: always !important; break-after: page !important;"
            : labelSize === "50x30"
            ? "width: 50mm !important; height: 30mm !important; padding: 2mm !important; page-break-after: always !important; break-after: page !important;"
            : "width: 63mm !important; height: 34mm !important; padding: 2.5mm !important; margin: 1.5mm !important; float: right !important;"
        }
      }
    }
  `;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-w-2xl">
        <style dangerouslySetInnerHTML={{ __html: printStyles }} />
        <DialogHeader>
          <DialogTitle className="font-heading text-base">طباعة ملصقات الباركود</DialogTitle>
          <DialogDescription>
            {productName} — {rows.length} ملصقًا • اختر مقاس الملصق المتوافق مع طابعتك ثم اطبع
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-muted-foreground">مقاس الورق:</span>
            <div className="w-[190px]">
              <Select value={labelSize} onValueChange={setLabelSize}>
                <SelectTrigger className="h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="38x25">ملصق حراري ٣٨ × ٢٥ مم</SelectItem>
                  <SelectItem value="50x30">ملصق حراري ٥٠ × ٣٠ مم</SelectItem>
                  <SelectItem value="a4">ورق A4 — شبكة ملصقات</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <p className="num text-xs text-muted-foreground">إجمالي الملصقات: {rows.length}</p>
        </div>

        <div className="max-h-[52vh] overflow-y-auto scroll-slim rounded-xl border border-dashed border-border bg-muted/30 p-3">
          <div id="fihrist-barcode-print-area" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {rows.map((row) => {
              const code = row.barcode || row.sku || "";
              const displayText = getBarcodeDisplayText(code);

              return (
                <div
                  key={row.id}
                  className="fihrist-barcode-label-item flex flex-col justify-between rounded-lg border border-black/15 bg-white p-2 text-black shadow-xs"
                >
                  <div>
                    <div className="flex items-center justify-between gap-1">
                      <p className="truncate text-[10.5px] font-bold text-black">{shopName}</p>
                      <p className="num text-[10px] font-bold text-black">{fmtMoney(row.sellPrice)}</p>
                    </div>
                    <p className="truncate text-[9.5px] text-black/80">{productName}</p>
                    <p className="text-[9.5px] font-semibold text-black/80">
                      {[row.color, row.size].filter(Boolean).join(" / ") || "مقاس موحد"}
                    </p>
                  </div>

                  <div className="my-1 flex items-center justify-center">
                    <BarcodeBars code={code} format={barcodeFormat} className="h-7 w-full max-w-[140px]" />
                  </div>

                  <p className="num text-center text-[9px] font-mono tracking-wider text-black">
                    {displayText}
                  </p>
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex gap-2">
          <Button variant="outline" className="flex-1" onClick={() => onOpenChange(false)}>
            إغلاق
          </Button>
          <Button className="flex-1 gap-2 font-bold" onClick={handlePrint}>
            <Printer className="h-4 w-4" />
            طباعة الملصقات
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
