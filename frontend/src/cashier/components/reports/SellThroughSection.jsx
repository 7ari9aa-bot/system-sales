import ReportTable, { ReportEmptyState } from "@/cashier/components/reports/ReportTable";
import { toneClass } from "@/cashier/components/reports/ProfitReportSection";
import {
  sellThroughColumns,
  sellThroughSummary,
  sellThroughTotalsRow,
} from "@/cashier/components/reports/sellThroughView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


const SUB = "mt-0.5 block text-[11px] text-muted-foreground";
const BAR_TRACK = "mt-1 block h-1.5 w-full min-w-[56px] bg-[#EFEBE3]";
const BAR_FILL = "block h-full bg-[#33322E]";

/**
 * التصريف حسب الموديل واللون والمقاس: اتباع كام وفاضل كام ونسبة اللي اتباع، الأعلى نسبة الأول، فالمقاس
 * اللي قرّب يخلص يبان فوق والمقاس الراكد يبان تحت. الأرقام كلها من الخادم، وأرقام المبيعات نفسها بتاعة
 * تقرير الربح فمفيش رقمين مختلفين لنفس الفترة.
 */
export default function SellThroughSection({ rows = [], totals = null }) {
  const t = useOptionalT();
  const list = rows ?? [];
  const columns = sellThroughColumns(t).map((c) => ({
    key: c.key,
    header: c.header,
    align: c.align,
    render: (r) => (
      <span className={toneClass(c.tone(r))}>
        {c.text(r)}
        {c.sub && c.sub(r) && <span className={SUB}>{c.sub(r)}</span>}
        {c.bar && (
          <span className={BAR_TRACK} aria-hidden="true">
            <span className={BAR_FILL} style={{ width: `${c.bar(r)}%` }} />
          </span>
        )}
      </span>
    ),
  }));
  const summary = sellThroughSummary(list, t);

  if (list.length === 0) {
    return (
      <ReportEmptyState
        title={localize(t, "cashier.reports.sellTitle", "نسبة البيع حسب الصنف")}
        description={localize(t, "cashier.reports.sellDescFallback", "المباع والمتبقي من كل موديل ولون ومقاس، الأعلى نسبة أولًا")}
        message={localize(t, "cashier.reports.sellEmpty", "لا توجد مبيعات ولا رصيد في هذه الفترة بالفلتر المختار. اختر فترة أطول أو أزل فلتر العلامة أو الموسم أو الخامة.")}
        columns={columns}
        footnote={localize(t, "cashier.reports.sellFootnote", "النسبة = ما بيع ÷ (ما بيع + المتبقي)، والمبيعات بعد المرتجعات كما في تقرير الربح.")}
      />
    );
  }

  return (
    <ReportTable
      title={localize(t, "cashier.reports.sellTitle", "نسبة البيع حسب الصنف")}
      description={summary || localize(t, "cashier.reports.sellDescFallback", "المباع والمتبقي من كل موديل ولون ومقاس، الأعلى نسبة أولًا")}
      columns={columns}
      rows={list}
      totals={sellThroughTotalsRow(totals, t)}
      footnote={localize(t, "cashier.reports.sellFootnote", "النسبة = ما بيع ÷ (ما بيع + المتبقي)، والمبيعات بعد المرتجعات كما في تقرير الربح.")}
    />
  );
}
