import FormField from "@/cashier/components/products/FormField";
import { DOT, GRID2, READONLY, SECTION, SECTION_HEAD, SECTION_HINT, SECTION_TITLE } from "@/cashier/components/products/formStyles";
import { fmtInt } from "@/cashier/lib/format";

// ملخص سريع يُحدَّث من جدول التركيبات. `rows` هي الصفوف الفعّالة (وفيها صف
// افتراضي وحيد لما مفيش جدول مولّد أصلاً)، فعدد التركيبات بييجي من `variantCount`
// — عدد صفوف الجدول المولّد فعلاً — مش من طول `rows`، وإلا الملخص كان بيعرض
// «تركيبة 1» قبل أي توليد. الإجمالي بيتحسب من `rows` عشان يفضل هو كمية الموديل
// حتى من غير تركيبات (الموديل القياسي).
export default function ProductSummarySection({ rows, variantCount }) {
  const pieces = rows.reduce((sum, row) => sum + Number(row.stock || 0), 0);
  const count = variantCount ?? rows.length;

  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>ملخص المخزون</h2>
        <span className={SECTION_HINT}>يُحدَّث تلقائياً من جدول التركيبات</span>
      </div>

      <div className={GRID2}>
        <FormField label="عدد التركيبات">
          <div className={READONLY}>{fmtInt(count)}</div>
        </FormField>
        <FormField label="إجمالي الرصيد الافتتاحي">
          <div className={READONLY}>
            {fmtInt(pieces)} <span className="ms-1 text-xs font-normal text-muted-foreground">قطعة</span>
          </div>
        </FormField>
      </div>
    </div>
  );
}