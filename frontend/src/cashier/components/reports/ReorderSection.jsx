import ReportTable, { ReportEmptyState } from "@/cashier/components/reports/ReportTable";
import { toneClass } from "@/cashier/components/reports/ProfitReportSection";
import {
  reorderColumns,
  reorderSummary,
  reorderTotalsRow,
} from "@/cashier/components/reports/reorderView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

const SUB = "mt-0.5 block text-[11px] text-muted-foreground";

/**
 * تنبيه إعادة الطلب: مقاسات وصلت لحد المحل أو تحته، بسرعة بيعها واللي فاضل يكفي كام
 * يوم. «اطلب على الأقل» بيرجّع الرف لحدّه بس؛ الزيادة فوق كده قرار صاحب المحل وسرعة
 * البيع قدامه. البيع القليل بيُقال عيّنة صغيرة ومفيش أيام تغطية متخمّنة.
 */
export default function ReorderSection({ windowDays = null, rows = [], totals = null }) {
  const t = useOptionalT();
  const list = rows ?? [];
  const columns = reorderColumns(t).map((c) => ({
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

  if (list.length === 0) {
    return (
      <ReportEmptyState
        title={localize(t, "cashier.reports.reorderTitle", "إعادة الطلب")}
        description={reorderSummary(totals, windowDays, t) || undefined}
        message={localize(t, "cashier.reports.reorderEmpty", "لا يوجد مقاس عند حد إعادة الطلب أو تحته حاليًا.")}
        columns={columns}
        footnote={localize(t, "cashier.reports.reorderFootnote", "الحد هو حد المحل نفسه (حد المقاس، أو حد المحل العام إن لم يُحدَّد)، وسرعة البيع صافي القطع التي خرجت من الرف في الفترة. «اطلب على الأقل» يعيد الرف إلى حدّه فقط.")}
      />
    );
  }

  return (
    <ReportTable
      title={localize(t, "cashier.reports.reorderTitle", "إعادة الطلب")}
      description={reorderSummary(totals, windowDays, t)}
      columns={columns}
      rows={list}
      totals={reorderTotalsRow(totals, t)}
      footnote={localize(t, "cashier.reports.reorderFootnote", "الحد هو حد المحل نفسه (حد المقاس، أو حد المحل العام إن لم يُحدَّد)، وسرعة البيع صافي القطع التي خرجت من الرف في الفترة. «اطلب على الأقل» يعيد الرف إلى حدّه فقط.")}
    />
  );
}
