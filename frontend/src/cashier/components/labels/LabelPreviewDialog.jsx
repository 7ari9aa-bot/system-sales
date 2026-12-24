import { Printer } from "lucide-react";
import { useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Switch } from "@/cashier/components/ui/switch";
import { resolveBarcodeFormat } from "@/cashier/components/ui-kit/BarcodeBars";
import { LabelCard, LabelPrintArea, PAPER_SIZES, labelPrintStyles, useLabelPrinting } from "@/cashier/components/labels/LabelPrintArea";
import { BTN, BTN_PRIMARY, FIELD_SELECT, SWITCH } from "@/cashier/components/labels/labelStyles";
import { useShopName } from "@/cashier/lib/useShopName";
import { useBarcodeFormat, usePersistedLabelChoices } from "@/cashier/lib/useBarcodeFormat";
import { useOptionalLang } from "@/lib/i18n";
import { fmtInt } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";

const PAPER_GRID = {
  "38x25": "grid-cols-2 sm:grid-cols-4",
  "50x30": "grid-cols-2 sm:grid-cols-3",
  a4: "grid-cols-2 sm:grid-cols-3",
};

const MAX_PREVIEW = 60;
const FORMAT_LABEL = { code128: "Code-128", ean13: "EAN-13", upc_a: "UPC-A", qr: "QR" };

// معاينة وطباعة ملصقات الباركود: المقاس، محتوى الملصق، ثم الطباعة.
// المعاينة تعرض أول ٦٠ بس، لكن الطباعة بتشمل الكل وبمقاس الورق الحقيقي (D-01).
export default function LabelPreviewDialog({ open, onOpenChange, rows }) {
  const shopName = useShopName();
  const format = useBarcodeFormat(open);
  const dir = useOptionalLang() === "en" ? "ltr" : "rtl";
  const { labelSize: paper, setLabelSize: setPaper, showPrice, setShowPrice } = usePersistedLabelChoices(open);
  const [showShop, setShowShop] = useState(true);
  const { printing, print } = useLabelPrinting();

  const labels = rows.flatMap((row) => Array.from({ length: row.qty }, (_, i) => ({ ...row, key: `${row.id}-${i}` })));
  const visible = labels.slice(0, MAX_PREVIEW);
  // Codes that cannot be encoded in the shop's chosen format fall back to
  // Code-128 — say so, with the count, instead of silently printing another
  // symbology than the one the owner picked (D-04).
  const fallbackCount =
    format === "auto" ? 0 : labels.filter((l) => resolveBarcodeFormat(l.barcode || l.sku || "", format) !== format).length;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-w-3xl rounded-lg border-border rounded-2xl border border-border bg-card shadow-card p-4 text-foreground">
        <style dangerouslySetInnerHTML={{ __html: labelPrintStyles(paper) }} />
        <DialogHeader>
          <DialogTitle className="font-heading text-[15px] font-semibold">معاينة ملصقات الباركود</DialogTitle>
          <DialogDescription className="num text-[12px] text-muted-foreground">
            {fmtInt(rows.length)} صنفًا • {fmtInt(labels.length)} ملصقًا — اضبط المقاس ثم اطبع الملصقات
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-[18px] text-[12px] font-medium">
          <Select value={paper} onValueChange={setPaper}>
            <SelectTrigger className={cn(FIELD_SELECT, "w-[210px]")} aria-label="مقاس الملصق">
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

          <label className="flex min-h-9 items-center gap-3">
            <Switch checked={showShop} onCheckedChange={setShowShop} className={SWITCH} />
            اسم المحل
          </label>

          <label className="flex min-h-9 items-center gap-3">
            <Switch checked={showPrice} onCheckedChange={setShowPrice} className={SWITCH} />
            السعر
          </label>

          {format !== "auto" && <span className="text-muted-foreground">صيغة الباركود: {FORMAT_LABEL[format]}</span>}
        </div>

        {fallbackCount > 0 && (
          <p role="alert" className="num rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] font-semibold text-amber-800">
            {fmtInt(fallbackCount)} ملصقًا أكوادها لا تنفع بصيغة {FORMAT_LABEL[format]}، فستُطبع بصيغة Code-128 بدلًا منها.
          </p>
        )}

        <div className="max-h-[52vh] overflow-y-auto scroll-slim">
          <div className={cn("grid gap-3 rounded-lg border p-2.5 border-dashed border-border bg-muted", PAPER_GRID[paper] ?? PAPER_GRID["38x25"])}>
            {visible.map((label) => (
              <LabelCard key={label.key} label={label} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} />
            ))}
          </div>

          {labels.length > visible.length && (
            <p className="num mt-3 text-center text-[11px] text-muted-foreground">
              المعاينة تعرض أول {fmtInt(visible.length)} ملصقًا، وستُطبع جميع الملصقات ({fmtInt(labels.length)}).
            </p>
          )}
        </div>

        {printing && (
          <LabelPrintArea labels={labels} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} />
        )}

        <div className="mt-3 flex gap-3">
          <Button variant="outline" className={cn(BTN, "min-h-10 flex-1 justify-center")} onClick={() => onOpenChange(false)}>
            إغلاق
          </Button>
          <Button className={cn(BTN_PRIMARY, "min-h-10 flex-1 justify-center")} disabled={labels.length === 0} onClick={print}>
            <Printer />
            طباعة {fmtInt(labels.length)} ملصق
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
