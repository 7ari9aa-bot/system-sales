import ReportTable from "@/cashier/components/reports/ReportTable";
import {
  costWarning,
  profitColumns,
  returnCostNotice,
  profitFootnote,
  profitTotalsRow,
} from "@/cashier/components/reports/profitView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// الأنماط اللي بتفرّق الصف عن الصف: العنوان الأساسي، السطر اللي تحته، والرقم.
// "loss" هو الأحمر الوحيد في الجدول: خسارة لازم تبان خسارة، مش رقم عادي.
const TONE = {
  main: "block text-[12px] font-semibold text-[#33322E]",
  strong: "num text-[12px] font-semibold text-[#33322E]",
  muted: "num text-[12px] text-[#7A766C]",
  loss: "num text-[12px] font-semibold text-rose-600",
  "": "num text-[12px]",
};
const SUB = "mt-0.5 block text-[11px] text-[#7A766C]";
const MARK = "ms-1 text-[10px] text-[#7A766C]";

/** The classes for a cell, so a loss and a profit never share a colour. */
export const toneClass = (tone) => TONE[tone] ?? TONE[""];

/**
 * الربح حسب الموديل واللون والمقاس من دفاتر المحل نفسها: الإيراد بعد الخصومات والمرتجعات،
 * والتكلفة من شرائح الشراء الفعلية. الرقم اللي الدفاتر مش قادرة تقوله بيُقال صريحًا:
 * قطعة اتباعت من غير تكلفة مسجّلة بترفع الربح، فبيظهر تحذير بعددها بدل ما الرقم يعدّي.
 */
export default function ProfitReportSection({ rows = [], totals = null }) {
  const t = useOptionalT();
  const list = rows ?? [];
  const columns = profitColumns(t).map((c) => ({
    key: c.key,
    header: c.header,
    align: c.align,
    render: (r) => (
      <span className={toneClass(c.tone(r))}>
        {c.text(r)}
        {c.sub && c.sub(r) && <span className={SUB}>{c.sub(r)}</span>}
        {c.mark && c.mark(r) && <span className={MARK}>{c.mark(r)}</span>}
      </span>
    ),
  }));

  const warning = costWarning(totals, list, t);
  const estimated = returnCostNotice(totals, t);

  return (
    <div>
      {warning && (
        <p
          className="border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-[11.5px] font-medium text-amber-800"
          role="alert"
        >
          {warning}
        </p>
      )}
      {estimated && (
        <p className="mt-2 border border-slate-300 bg-slate-50 px-3.5 py-2.5 text-[11.5px] font-medium text-slate-700">
          {estimated}
        </p>
      )}
      {list.length === 0 ? (
        // حالة فاضية أمينة: بتقول إن مفيش بيع في الفترة/الفلتر ده، مش بتعرض صفوف صفراء توهم برقم.
        <div className="border border-[#DED8CD] bg-white">
          <div className="border-b border-[#DED8CD] px-3.5 py-2">
            <h2 className="font-heading text-[13px] font-bold text-[#33322E]">{localize(t, "cashier.reports.profitTitle", "الربح حسب الصنف")}</h2>
          </div>
          <p className="px-3.5 py-10 text-center text-[12px] text-[#7A766C]" role="status">
            {localize(t, "cashier.reports.profitEmpty", "لا توجد مبيعات في هذه الفترة بالفلتر المختار، فلا ربح يُحسب. اختر فترة أطول أو أزل فلتر العلامة أو الموسم.")}
          </p>
        </div>
      ) : (
        <ReportTable
          title={localize(t, "cashier.reports.profitTitle", "الربح حسب الصنف")}
          description={localize(t, "cashier.reports.profitDesc", "إيراد وتكلفة وربح كل موديل ولون ومقاس في الفترة، الأعلى ربحًا الأول")}
          columns={columns}
          rows={list}
          totals={profitTotalsRow(totals, t)}
          footnote={profitFootnote(totals, list, t) || undefined}
        />
      )}
    </div>
  );
}
