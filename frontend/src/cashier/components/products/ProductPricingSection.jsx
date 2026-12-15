import { Input } from "@/cashier/components/ui/input";
import FormField from "@/cashier/components/products/FormField";
import { DOT, GRID3, INPUT, SECTION, SECTION_HEAD, SECTION_TITLE } from "@/cashier/components/products/formStyles";
import { Sparkles } from "lucide-react";

// الأسعار الافتراضية والكمية (عدد القطع) وحد التنبيه للموديل
export default function ProductPricingSection({ form, onPatch, rowsCount = 0, onDistributeQuantity, quantityReadOnly = false }) {
  const qty = Number(form.totalQuantity) || 0;

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>الأسعار والكمية الإجمالية (عدد القطع)</h2>
      </div>

      <div className={GRID3}>
        <FormField label="سعر البيع (ج.م) *">
          <Input
            type="number"
            value={form.sellPrice}
            min={0}
            step="0.01"
            placeholder="مثال: 450"
            onChange={(e) => onPatch({ sellPrice: e.target.value })}
            className={`${INPUT} num font-semibold`}
          />
        </FormField>

        <FormField label="تكلفة الوحدة / الشراء (ج.م)">
          <Input
            type="number"
            value={form.unitCost ?? ""}
            min={0}
            step="0.01"
            disabled={Boolean(form.costLocked)}
            placeholder="تسيبها فاضية = تكلفة مجهولة"
            onChange={(e) => onPatch({ unitCost: e.target.value })}
            className={`${INPUT} num`}
          />
          <p className="text-[11px] text-muted-foreground">
            {form.costLocked
              ? "متوسط التكلفة للقراءة فقط: بيتحسب من الاستلامات في المشتريات، مش من هنا."
              : "دي تكلفة الرصيد الافتتاحي بس لو كتبت كمية. بعد كده متوسط التكلفة بيتحسب من «وصلت بضاعة» في المشتريات."}
          </p>
        </FormField>

        {!quantityReadOnly && (
        <FormField label="رصيد افتتاحي (اختياري — صفر مسموح)">
          <div className="flex flex-col gap-3">
            <Input
              type="number"
              value={form.totalQuantity ?? ""}
              min={0}
              step="1"
              placeholder={quantityReadOnly ? "غير معروف الآن" : "0 = تعريف المنتج بس"}
              readOnly={quantityReadOnly}
              aria-readonly={quantityReadOnly || undefined}
              onChange={(e) => onPatch({ totalQuantity: e.target.value })}
              className={`${INPUT} num font-bold text-primary`}
            />
            {quantityReadOnly && (
              <p className="text-[11px] text-muted-foreground">
                ده الرصيد الحالي من المخزون. يتغيّر من الجرد أو حركات المخزون في{" "}
                <a href="/cashier/inventory" className="font-bold text-primary hover:underline">شاشة المخزون</a>
                ، مش من تعديل المنتج.
              </p>
            )}
            {!quantityReadOnly && (
              <p className="text-[11px] text-muted-foreground">
                سيبها صفر واحفظ المنتج تعريف بس، وبعدين سجّل الكميات من المشتريات «وصلت بضاعة» بمصفوفة لون × مقاس. أي كمية هنا بتتسجل حركة رصيد افتتاحي في المخزن المختار تحت.
              </p>
            )}
            {!quantityReadOnly && rowsCount > 1 && qty > 0 && onDistributeQuantity && (
              <button
                type="button"
                onClick={() => onDistributeQuantity(qty)}
                className="flex items-center gap-1 text-[11px] font-bold text-primary hover:underline cursor-pointer"
              >
                <Sparkles className="h-3 w-3" />
                توزيع الـ {qty} قطعة بالتساوي على {rowsCount} تركيبة
              </button>
            )}
          </div>
        </FormField>
        )}
        {quantityReadOnly && (
          <p className="text-[11px] leading-relaxed text-muted-foreground">
            الرصيد الحالي ظاهر في «ملخص المخزون» وجدول التركيبات تحت، ويتغيّر من الجرد أو حركات المخزون في{" "}
            <a href="/cashier/inventory" className="font-bold text-primary hover:underline">شاشة المخزون</a>
            ، مش من تعديل المنتج.
          </p>
        )}

        <FormField label="حد التنبيه عند انخفاض المخزون">
          <Input
            type="number"
            value={form.threshold}
            min={0}
            step="1"
            placeholder="مثال: 5"
            onChange={(e) => onPatch({ threshold: e.target.value })}
            className={`${INPUT} num`}
          />
        </FormField>
      </div>
    </div>
  );
}
