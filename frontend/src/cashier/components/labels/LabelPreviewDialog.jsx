import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Switch } from "@/cashier/components/ui/switch";
import { resolveBarcodeFormat } from "@/cashier/components/ui-kit/BarcodeBars";
import { LABEL_GEOMETRY, LabelCard, LabelPrintArea, PAPER_SIZES, labelPrintStyles, useLabelPrinting } from "@/cashier/components/labels/LabelPrintArea";
import { useShopName } from "@/cashier/lib/useShopName";
import { useBarcodeFormat, usePersistedLabelChoices } from "@/cashier/lib/useBarcodeFormat";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { fmtInt } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";

const PAPER_GRID = {
  "38x25": "grid-cols-2 sm:grid-cols-4",
  "50x30": "grid-cols-2 sm:grid-cols-3",
  a4: "grid-cols-2 sm:grid-cols-3",
};

const MAX_PREVIEW = 60;
const FORMAT_LABEL = { code128: "Code-128", ean13: "EAN-13", upc_a: "UPC-A", qr: "QR" };

/**
 * Label preview + print. Preview cards carry the label's exact aspect
 * ratio (38/25, 50/30, 63/34) so the shape on screen is the shape on
 * paper; printing uses exact mm @page and includes EVERY label, not
 * just the preview sample. Choices (size, price, shop) are the shop's
 * saved settings — passed in from the page, or read here when the dialog
 * is opened from elsewhere (product editor).
 */
export default function LabelPreviewDialog({ open, onOpenChange, rows, choices: choicesProp }) {
  const t = useOptionalT();
  const shopName = useShopName();
  const format = useBarcodeFormat(open);
  const dir = useOptionalLang() === "en" ? "ltr" : "rtl";
  const ownChoices = usePersistedLabelChoices(open && !choicesProp);
  const { labelSize: paper, setLabelSize: setPaper, showPrice, setShowPrice, showShop, setShowShop } = choicesProp ?? ownChoices;
  const { printing, print } = useLabelPrinting();

  const labels = rows.flatMap((row) => Array.from({ length: row.qty }, (_, i) => ({ ...row, key: `${row.id}-${i}` })));
  const visible = labels.slice(0, MAX_PREVIEW);
  // Codes that cannot be encoded in the shop's chosen format fall back to
  // Code-128 — say so, with the count, instead of silently printing another
  // symbology than the one the owner picked (D-04).
  const fallbackCount =
    format === "auto" ? 0 : labels.filter((l) => resolveBarcodeFormat(l.barcode || l.sku || "", format) !== format).length;
  const geo = LABEL_GEOMETRY[paper] ?? LABEL_GEOMETRY["38x25"];

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-w-3xl rounded-2xl border border-border bg-white p-5 text-foreground">
        <style dangerouslySetInnerHTML={{ __html: labelPrintStyles(paper) }} />
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">{t("lbl.previewTitle", "معاينة ملصقات الباركود")}</DialogTitle>
          <DialogDescription className="num text-[12px] text-muted-foreground">
            {t("lbl.previewSub", { variants: fmtInt(rows.length), labels: fmtInt(labels.length), _fallback: "{variants} صنفًا • {labels} ملصقًا — اضبط المقاس ثم اطبع" })}
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px] font-semibold">
          <Select value={paper} onValueChange={setPaper}>
            <SelectTrigger className="h-9 w-[210px] rounded-lg border-border bg-white" aria-label={t("lbl.size", "مقاس الملصق")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PAPER_SIZES.map((p) => (
                <SelectItem key={p.key} value={p.key}>
                  {t(`lbl.size.${p.key}`, p.label)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <label className="flex min-h-9 cursor-pointer items-center gap-2">
            <Switch checked={showShop} onCheckedChange={setShowShop} aria-label={t("lbl.showShop", "اسم المحل")} />
            {t("lbl.showShop", "اسم المحل")}
          </label>

          <label className="flex min-h-9 cursor-pointer items-center gap-2">
            <Switch checked={showPrice} onCheckedChange={setShowPrice} aria-label={t("lbl.showPrice", "السعر")} />
            {t("lbl.showPrice", "السعر")}
          </label>

          {format !== "auto" && (
            <span className="text-muted-foreground">
              {t("lbl.format", { format: FORMAT_LABEL[format], _fallback: "صيغة الباركود: {format}" })}
            </span>
          )}
        </div>

        <p className="text-[12px] leading-[18px] text-muted-foreground">
          {t("lbl.previewGeometry", {
            size: `${geo.widthMm}×${geo.heightMm}`,
            _fallback: "المعاينة بنفس نسبة أبعاد الملصق الحقيقي ({size} مم)، والطباعة بالمقاس الفعلي. في نافذة الطباعة اختر مقاس الورق نفسه و«الحجم الفعلي 100%».",
          })}
        </p>

        {fallbackCount > 0 && (
          <p role="alert" className="num rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] font-semibold text-amber-800">
            {t("lbl.formatFallback", { count: fmtInt(fallbackCount), format: FORMAT_LABEL[format], _fallback: "{count} ملصقًا أكوادها لا تنفع بصيغة {format}، فستُطبع بصيغة Code-128 بدلًا منها." })}
          </p>
        )}

        <div className="max-h-[52vh] overflow-y-auto scroll-slim">
          <div className={cn("grid gap-3 rounded-xl border border-dashed border-border bg-[#f7fafa] p-3", PAPER_GRID[paper] ?? PAPER_GRID["38x25"])}>
            {visible.map((label) => (
              <div key={label.key} style={{ aspectRatio: `${geo.widthMm} / ${geo.heightMm}` }} className="min-h-0">
                <LabelCard label={label} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} className="h-full" />
              </div>
            ))}
          </div>

          {labels.length > visible.length && (
            <p className="num mt-3 text-center text-[12px] text-muted-foreground">
              {t("lbl.previewSample", { shown: fmtInt(visible.length), total: fmtInt(labels.length), _fallback: "المعاينة تعرض أول {shown} ملصقًا، وستُطبع جميع الملصقات ({total})." })}
            </p>
          )}
        </div>

        {printing && (
          <LabelPrintArea labels={labels} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} />
        )}

        <div className="flex gap-3">
          <Button variant="outline" className="h-10 flex-1 justify-center font-semibold" onClick={() => onOpenChange(false)}>
            {t("lbl.close", "إغلاق")}
          </Button>
          <Button className="h-10 flex-1 justify-center font-bold" disabled={labels.length === 0} onClick={print}>
            <Printer className="h-4 w-4" />
            {t("lbl.printCount", { count: fmtInt(labels.length), _fallback: "طباعة {count} ملصق" })}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
