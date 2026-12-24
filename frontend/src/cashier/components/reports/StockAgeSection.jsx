import ReportTable, { ReportEmptyState } from "@/cashier/components/reports/ReportTable";
import { toneClass } from "@/cashier/components/reports/ProfitReportSection";
import {
  stockAgeBucketColumns,
  stockAgeBucketTotalsRow,
  stockAgeColumns,
  stockAgeCostWarning,
} from "@/cashier/components/reports/stockAgeView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { fmtInt } from "@/cashier/lib/format";

const SUB = "mt-0.5 block text-[11px] text-muted-foreground";

const draw = (columns) =>
  columns.map((c) => ({
    key: c.key,
    header: c.header,
    align: c.align,
    render: (r) => (
      <span className={toneClass(c.tone(r))}>
        {c.text(r)}
        {c.sub && c.sub(r) && <span className={SUB}>{c.sub(r)}</span>}
      </span>
    ),
  }));

/**
 * عمر المخزون: الفلوس اللي على الرف عمرها قد إيه. شرائح عمر بقيمتها بالتكلفة، وبعدها
 * أقدم المقاسات بالاسم عشان صاحب المحل يقرر: تخفيض، نقل لفرع تاني، أو إرجاع للمورد.
 * العمر من أول مرة المقاس دخل المخزن، والقيمة بالتكلفة المتوسطة، والمجهول بيُقال.
 */
export default function StockAgeSection({ buckets = [], rows = [], rowsTruncated = 0, totals = null }) {
  const t = useOptionalT();
  const warning = stockAgeCostWarning(totals, t);
  const hasStock = (rows ?? []).length > 0 || (totals?.unitsOnHand ?? 0) > 0;

  if (!hasStock) {
    return (
      <ReportEmptyState
        title={localize(t, "cashier.reports.ageTitle", "عمر المخزون")}
        description={localize(t, "cashier.reports.ageDesc", "عدد القطع وقيمتها بالتكلفة في كل شريحة عمر، الأحدث أولًا")}
        message={localize(t, "cashier.reports.ageEmpty", "لا يوجد مخزون قابل للبيع على الرف حالياً، فلا عمر يُحسب.")}
        columns={draw(stockAgeBucketColumns(t))}
        footnote={localize(t, "cashier.reports.ageFootnote", "العمر من أول مرة دخل فيها المقاس المخزن (عمر المقاس على الرف، لا كل قطعة على حدة)، والمخزون القابل للبيع فقط، والقيمة بالتكلفة المتوسطة.")}
      />
    );
  }

  return (
    <div className="space-y-4">
      {warning && (
        <p
          className="border border-[var(--ds-warning)] bg-[var(--ds-warning-soft)] px-3.5 py-2.5 text-[11.5px] font-medium text-[var(--ds-warning)]"
          role="alert"
        >
          {warning}
        </p>
      )}
      <ReportTable
        title={localize(t, "cashier.reports.ageTitle", "عمر المخزون")}
        description={localize(t, "cashier.reports.ageDesc", "عدد القطع وقيمتها بالتكلفة في كل شريحة عمر، الأحدث أولًا")}
        columns={draw(stockAgeBucketColumns(t))}
        rows={buckets ?? []}
        totals={stockAgeBucketTotalsRow(totals, t)}
        footnote={localize(t, "cashier.reports.ageFootnote", "العمر من أول مرة دخل فيها المقاس المخزن (عمر المقاس على الرف، لا كل قطعة على حدة)، والمخزون القابل للبيع فقط، والقيمة بالتكلفة المتوسطة.")}
      />
      <ReportTable
        title={localize(t, "cashier.reports.ageOldestTitle", "أقدم المقاسات على الرف")}
        description={
          rowsTruncated > 0
            ? localize(t, "cashier.reports.ageOldestTruncated", "الأقدم أولًا، و{n} مقاس أحدث غير معروض هنا", { n: fmtInt(rowsTruncated) })
            : localize(t, "cashier.reports.ageOldestDesc", "الأقدم أولًا، وعند تساوي العمر الأكبر قيمة أولًا")
        }
        columns={draw(stockAgeColumns(t))}
        rows={rows ?? []}
      />
    </div>
  );
}
