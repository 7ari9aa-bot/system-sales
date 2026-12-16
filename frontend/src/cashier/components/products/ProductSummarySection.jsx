import { fmtInt } from "@/cashier/lib/format";

// سطر ملخص واحد يُحدَّث من جدول التركيبات (P4: رقمان لا يستحقان كارتًا كاملًا).
// `rows` هي الصفوف الفعّالة، فعدد التركيبات يأتي من `variantCount` — عدد صفوف
// الجدول المولّد فعلًا — لا من طول `rows`. رصيد تركيبة محفوظة قد يكون غير معروف
// (قراءة المخزون تعذّرت): هذا ليس صفرًا، فيُقال «غير معروف الآن» صراحة.
export default function ProductSummarySection({ rows, variantCount }) {
  const stockUnknown = rows.some((row) => row.stock == null);
  const pieces = rows.reduce((sum, row) => sum + Number(row.stock || 0), 0);
  const count = variantCount ?? rows.length;

  return (
    <p className="num flex flex-wrap items-center gap-x-2 gap-y-1 pt-1 text-[13px] text-muted-foreground" aria-label="ملخص المخزون">
      <span className="font-semibold text-foreground">ملخص المخزون:</span>
      <span>{count > 0 ? `${fmtInt(count)} تركيبة` : "التركيبات لم تُولَّد بعد"}</span>
      <span aria-hidden="true">·</span>
      <span>إجمالي القطع {stockUnknown ? "غير معروف الآن" : `${fmtInt(pieces)} قطعة`}</span>
    </p>
  );
}
