import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Switch } from "@/cashier/components/ui/switch";
import { PAPER_SIZES } from "@/cashier/components/labels/LabelPrintArea";
import { fmtDate } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { cn } from "@/cashier/lib/utils";

const SEG = "inline-flex rounded-lg bg-muted p-0.5";
const SEG_BTN = "h-8 cursor-pointer rounded-md px-3.5 text-[13px] font-semibold text-muted-foreground transition-colors";
const SEG_ON = "bg-white text-foreground shadow-sm";
const FIELD_LABEL = "mb-1 block text-[12px] font-semibold text-muted-foreground";
const CONTROL = "h-9 rounded-lg border-border bg-white text-[13px]";

/**
 * The one control card (model: barcode-page/index.html): source first
 * (purchase invoice with sound quantities, or manual), then the label
 * choices that are saved for the shop. No filter panel, no quick-fill.
 */
export default function LabelFilters({
  source, onSource, orders = [], poId, onPo,
  term, onTerm, category, onCategory, categories = [], choices,
}) {
  const t = useOptionalT();
  const { labelSize, setLabelSize, showPrice, setShowPrice, showShop, setShowShop } = choices;
  // التصنيفات مشتقة من منتجات عليها تصنيف فعلًا؛ فراغها حالة حقيقية
  // تُقال وتُشرح، لا قائمة فيها «الكل» فقط كأنها اختيار.
  const noCategories = categories.length === 0;
  return (
    <section aria-label={t("lbl.controls", "مصدر الملصقات وإعداداتها")} className="flex flex-wrap items-start gap-x-4 gap-y-3 rounded-xl border border-border bg-white px-4 py-3">
      <div>
        <span className={FIELD_LABEL}>{t("lbl.source", "المصدر")}</span>
        <div className={SEG} role="group" aria-label={t("lbl.source", "المصدر")}>
          <button type="button" aria-pressed={source === "invoice"} onClick={() => onSource("invoice")}
            className={cn(SEG_BTN, source === "invoice" && SEG_ON)}>
            {t("lbl.sourceInvoice", "من فاتورة توريد")}
          </button>
          <button type="button" aria-pressed={source === "manual"} onClick={() => onSource("manual")}
            className={cn(SEG_BTN, source === "manual" && SEG_ON)}>
            {t("lbl.sourceManual", "يدوي")}
          </button>
        </div>
      </div>

      {source === "invoice" ? (
        <div className="min-w-64 flex-[2_1_320px]">
          <Label className={FIELD_LABEL} htmlFor="lbl-invoice">{t("lbl.invoice", "فاتورة التوريد (المستلمة كليًا أو جزئيًا)")}</Label>
          <Select value={poId || "none"} onValueChange={onPo}>
            <SelectTrigger id="lbl-invoice" className={cn(CONTROL, "w-full")}>
              <SelectValue placeholder={t("lbl.pickInvoice", "اختر فاتورة…")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">{t("lbl.pickInvoice", "اختر فاتورة…")}</SelectItem>
              {orders.map((o) => (
                <SelectItem key={o.id} value={o.id}>
                  {o.number} • {o.supplierName} • {fmtDate(o.date)} • {t(`pur.receipt.${o.receipt}`, o.receipt)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      ) : (
        <>
          <div className="min-w-56 flex-[2_1_280px]">
            <Label className={FIELD_LABEL} htmlFor="lbl-search">{t("lbl.search", "بحث بالاسم أو الكود أو الباركود")}</Label>
            <Input id="lbl-search" value={term} onChange={(e) => onTerm(e.target.value)}
              placeholder={t("lbl.searchPlaceholder", "تيشيرت، كود الصنف، الباركود…")} className={CONTROL} />
          </div>
          <div className="min-w-48 flex-[1_1_220px]">
            <Label className={FIELD_LABEL} htmlFor="lbl-category">{t("lbl.category", "التصنيف")}</Label>
            <Select value={category || "all"} onValueChange={onCategory} disabled={noCategories}>
              <SelectTrigger id="lbl-category" disabled={noCategories}
                title={noCategories ? t("lbl.noCategoriesHint", "لا منتج عليه تصنيف بعد — أسند تصنيفًا لمنتجاتك من صفحة المنتجات بزر «التصنيفات والعلامات» وسيظهر هنا للتصفية.") : undefined}
                className={cn(CONTROL, "w-full", noCategories && "cursor-not-allowed opacity-60")}>
                {/* النص صريح داخل الزر: الاعتماد على نص العنصر المختار ترك
                    الزر فارغًا بصريًا عندما لا تصنيفات (الفراغ المُبلَّغ). */}
                <SelectValue placeholder={noCategories ? t("lbl.noCategories", "لا تصنيفات بعد") : t("lbl.allCategories", "كل التصنيفات")}>
                  {noCategories ? t("lbl.noCategories", "لا تصنيفات بعد") : category || t("lbl.allCategories", "كل التصنيفات")}
                </SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{noCategories ? t("lbl.noCategories", "لا تصنيفات بعد") : t("lbl.allCategories", "كل التصنيفات")}</SelectItem>
                {categories.map((c) => (
                  <SelectItem key={c} value={c}>{c}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            {noCategories && (
              <p className="mt-1 text-[12px] leading-[18px] text-muted-foreground">
                {t("lbl.noCategoriesHint", "لا منتج عليه تصنيف بعد — أسند تصنيفًا لمنتجاتك من صفحة المنتجات بزر «التصنيفات والعلامات» وسيظهر هنا للتصفية.")}
              </p>
            )}
          </div>
        </>
      )}

      <div className="hidden h-14 w-px self-center bg-border lg:block" aria-hidden="true" />

      <div>
        <span className={FIELD_LABEL}>{t("lbl.size", "مقاس الملصق")}</span>
        <div className={SEG} role="group" aria-label={t("lbl.size", "مقاس الملصق")}>
          {PAPER_SIZES.map((p) => (
            <button key={p.key} type="button" aria-pressed={labelSize === p.key} onClick={() => setLabelSize(p.key)}
              className={cn(SEG_BTN, "num", labelSize === p.key && SEG_ON)}>
              {t(`lbl.size.${p.key}`, p.label)}
            </button>
          ))}
        </div>
      </div>

      <div>
        <span className={FIELD_LABEL}>{t("lbl.onLabel", "على الملصق")}</span>
        <div className="flex h-9 items-center gap-4">
          <label className="flex cursor-pointer items-center gap-2 text-[13px] font-semibold">
            <Switch checked={showPrice} onCheckedChange={setShowPrice} aria-label={t("lbl.showPrice", "السعر")} />
            {t("lbl.showPrice", "السعر")}
          </label>
          <label className="flex cursor-pointer items-center gap-2 text-[13px] font-semibold">
            <Switch checked={showShop} onCheckedChange={setShowShop} aria-label={t("lbl.showShop", "اسم المحل")} />
            {t("lbl.showShop", "اسم المحل")}
          </label>
        </div>
        <p className="mt-1 text-[12px] text-muted-foreground">{t("lbl.savedNote", "يتحفظان للمحل")}</p>
      </div>
    </section>
  );
}
