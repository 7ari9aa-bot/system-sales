import ReportTable from "@/cashier/components/reports/ReportTable";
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
      <div className="border border-border bg-card">
        <div className="border-b border-border px-3.5 py-2">
          <h2 className="font-heading text-[13px] font-bold text-foreground">{localize(t, "cashier.reports.reorderTitle", "إعادة الطلب")}</h2>
        </div>
        <p className="p-4 text-[12px] text-center text-muted-foreground" role="status">
          {localize(t, "cashier.reports.reorderEmpty", "مفيش مقاس عند حد إعادة الطلب أو تحته حالياً. الرف مغطي.")}
        </p>
      </div>
    );
  }

  return (
    <ReportTable
      title={localize(t, "cashier.reports.reorderTitle", "إعادة الطلب")}
      description={reorderSummary(totals, windowDays, t)}
      columns={columns}
      rows={list}
      totals={reorderTotalsRow(totals, t)}
      footnote={localize(t, "cashier.reports.reorderFootnote", "الحد هو حد المحل نفسه (حد المقاس، أو حد المحل العام لو ما اتحددش)، وسرعة البيع صافي القطع اللي خرجت من الرف في الفترة. «اطلب على الأقل» بيرجع الرف لحدّه بس.")}
    />
  );
}
