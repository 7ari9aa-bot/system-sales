import ReportTable, { ReportEmptyState } from "@/cashier/components/reports/ReportTable";
import { toneClass } from "@/cashier/components/reports/ProfitReportSection";
import {
  costGapWarning,
  deadStockColumns,
  deadStockHeader,
  deadStockTotalsRow,
} from "@/cashier/components/reports/deadStockView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { fmtInt } from "@/cashier/lib/format";


const SUB = "mt-0.5 block text-[11px] text-muted-foreground";

/**
 * المخزون الراكد: مقاسات فيها رصيد وما اتباعتش المدة اللي صاحب المتجر حدّدها. القيمة بالتكلفة،
 * والتكلفة المجهولة بتظهر شرطة وتحذير، مش صفر: مقاس مش عارفين تكلفته هو بالظبط اللي صاحب المتجر
 * محتاج ينتبه له.
 */
export default function DeadStockSection({ days = null, rows = [], totals = null }) {
  const t = useOptionalT();
  const list = rows ?? [];
  const columns = deadStockColumns(t).map((c) => ({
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
  const warning = costGapWarning(totals, t);
  const header = deadStockHeader(days, t);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      {warning && list.length > 0 && (
        <p
          className="border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-[11.5px] font-medium text-amber-800"
          role="alert"
        >
          {warning}
        </p>
      )}
      {list.length === 0 ? (
        <ReportEmptyState
          title={localize(t, "cashier.reports.deadTitle", "المخزون الراكد")}
          description={header || localize(t, "cashier.reports.deadDescFallback", "مقاسات فيها رصيد ولم تُبع منذ فترة")}
          message={days ? localize(t, "cashier.reports.deadEmptyDays", "لا يوجد مقاس له رصيد ولم يُبع منذ {n} يوم. وهذه المدة من إعدادات المتجر.", { n: fmtInt(days) }) : localize(t, "cashier.reports.deadEmpty", "لا يوجد مخزون راكد حالياً.")}
          columns={columns}
          footnote={localize(t, "cashier.reports.deadFootnote", "المدة من إعدادات المتجر، والقيمة بسعر الشراء. وما لم يُبع قط يُحتسب من أول مرة دخل المخزن.")}
        />
      ) : (
        <ReportTable
          title={localize(t, "cashier.reports.deadTitle", "المخزون الراكد")}
          description={header || localize(t, "cashier.reports.deadDescFallback", "مقاسات فيها رصيد ولم تُبع منذ فترة")}
          columns={columns}
          rows={list}
          totals={deadStockTotalsRow(totals, t)}
          footnote={localize(t, "cashier.reports.deadFootnote", "المدة من إعدادات المتجر، والقيمة بسعر الشراء. وما لم يُبع قط يُحتسب من أول مرة دخل المخزن.")}
        />
      )}
    </div>
  );
}
