import { Input } from "@/cashier/components/ui/input";
import FormField from "@/cashier/components/products/FormField";
import { DOT, GRID3, INPUT, SECTION, SECTION_HEAD, SECTION_TITLE } from "@/cashier/components/products/formStyles";

// الأسعار وحد التنبيه للموديل. منتج جديد = تعريف فقط؛ الرصيد الافتتاحي وتكلفته اختياريان مطويّان (P4).
export default function ProductPricingSection({ form, onPatch, rowsCount = 0, onDistributeQuantity, quantityReadOnly = false }) {
  const qty = Number(form.totalQuantity) || 0;

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>الأسعار</h2>
      </div>

      <div className={GRID3}>
        <FormField label="سعر البيع (ج.م) *">
          <Input
            type="number"
            value={form.sellPrice}
            min={0}
            step="0.01"
            placeholder="مثال: 450"
            aria-label="سعر البيع بالجنيه"
            onChange={(e) => onPatch({ sellPrice: e.target.value })}
            className={`${INPUT} num font-semibold`}
          />
        </FormField>

        {quantityReadOnly ? (
          <FormField label="سعر شراء القطعة (ج.م)">
            <Input
              type="number"
              value={form.unitCost ?? ""}
              min={0}
              step="0.01"
              disabled={Boolean(form.costLocked)}
              placeholder="اتركها فارغة إن لم تكن التكلفة معروفة"
              aria-label="سعر شراء القطعة بالجنيه"
              onChange={(e) => onPatch({ unitCost: e.target.value })}
              className={`${INPUT} num`}
            />
            <p className="text-[11px] text-muted-foreground">
              {form.costLocked
                ? "متوسط التكلفة للقراءة فقط: يُحسب من الاستلامات في المشتريات، لا من هنا."
                : "هذه تكلفة الرصيد الافتتاحي فقط إن كتبت كمية. بعد ذلك يُحسب متوسط التكلفة من «وصلت بضاعة» في المشتريات."}
            </p>
          </FormField>
        ) : null}
        {quantityReadOnly && (
          <p className="text-[11px] leading-relaxed text-muted-foreground">
            يظهر الرصيد الحالي في «ملخص المخزون» وجدول التركيبات في الأسفل، ويتغيّر من الجرد أو حركات المخزون في{" "}
            <a href="/cashier/inventory" className="font-bold text-primary hover:underline">شاشة المخزون</a>
            ، لا من تعديل المنتج.
          </p>
        )}

        <FormField label="حد التنبيه عند انخفاض المخزون">
          <Input
            type="number"
            value={form.threshold}
            min={0}
            step="1"
            placeholder="مثال: 5"
            aria-label="حد التنبيه عند انخفاض المخزون بالقطعة"
            onChange={(e) => onPatch({ threshold: e.target.value })}
            className={`${INPUT} num`}
          />
        </FormField>
      </div>

      {!quantityReadOnly && (
        <details
          className="rounded-xl border border-border bg-muted/30 px-3 py-2"
          open={Number(form.totalQuantity) > 0 || Boolean(form.unitCost)}
        >
          <summary className="cursor-pointer text-[13px] font-semibold text-foreground">
            رصيد افتتاحي (اختياري) — الأصل تعريف المنتج دون كمية
          </summary>
          <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
            اتركها صفرًا واحفظ المنتج تعريفًا فقط، ثم سجّل الكميات من المشتريات «وصلت بضاعة» بمصفوفة لون × مقاس. أي كمية هنا تُسجَّل حركة رصيد افتتاحي في المخزن المختار في الأسفل.
          </p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <FormField label="رصيد افتتاحي (اختياري — صفر مسموح)">
              <div className="flex flex-col gap-3">
                <Input
                  type="number"
                  value={form.totalQuantity ?? ""}
                  min={0}
                  step="1"
                  placeholder="0 = تعريف المنتج فقط"
                  aria-label="الرصيد الافتتاحي بالقطعة"
                  onChange={(e) => onPatch({ totalQuantity: e.target.value })}
                  className={`${INPUT} num font-bold text-primary`}
                />
                {rowsCount > 1 && qty > 0 && onDistributeQuantity && (
                  <button
                    type="button"
                    onClick={() => onDistributeQuantity(qty)}
                    className="flex items-center gap-1 text-[11px] font-bold text-primary hover:underline cursor-pointer"
                  >
                    توزيع الـ {qty} قطعة بالتساوي على {rowsCount} تركيبة
                  </button>
                )}
              </div>
            </FormField>
            <FormField label="سعر شراء القطعة (ج.م)">
              <Input
                type="number"
                value={form.unitCost ?? ""}
                min={0}
                step="0.01"
                disabled={Boolean(form.costLocked)}
                placeholder="اتركها فارغة إن لم تكن التكلفة معروفة"
                aria-label="سعر شراء القطعة بالجنيه"
                onChange={(e) => onPatch({ unitCost: e.target.value })}
                className={`${INPUT} num`}
              />
              <p className="text-[11px] text-muted-foreground">
                {form.costLocked
                  ? "متوسط التكلفة للقراءة فقط: يُحسب من الاستلامات في المشتريات، لا من هنا."
                  : "هذه تكلفة الرصيد الافتتاحي فقط إن كتبت كمية. بعد ذلك يُحسب متوسط التكلفة من «وصلت بضاعة» في المشتريات."}
              </p>
            </FormField>
          </div>
        </details>
      )}
    </div>
  );
}
