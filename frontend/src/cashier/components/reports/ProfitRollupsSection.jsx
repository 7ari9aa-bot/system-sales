import ReportTable from "@/cashier/components/reports/ReportTable";
import { toneClass } from "@/cashier/components/reports/ProfitReportSection";
import { profitRollupColumns, profitRollupTotalsRow } from "@/cashier/components/reports/profitView";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

const SUB = "mt-0.5 block text-[11px] text-muted-foreground";

const CUTS = [
  { key: "product", rowsKey: "byProduct", titleKey: "cashier.reports.rollupProduct", title: "الربح حسب المنتج" },
  { key: "size", rowsKey: "bySize", titleKey: "cashier.reports.rollupSize", title: "الربح حسب المقاس" },
  { key: "colour", rowsKey: "byColour", titleKey: "cashier.reports.rollupColour", title: "الربح حسب اللون" },
  { key: "branch", rowsKey: "byBranch", titleKey: "cashier.reports.rollupBranch", title: "الربح حسب الفرع" },
];

/**
 * نفس الربح مقطوع أربع قطعات: منتج ومقاس ولون وفرع. كل قطعة بتجمع لنفس الإجمالي،
 * والفرع هو المخزن اللي البيع خرج منه؛ بيع ما اتحركش له مخزون بيظهر «فرع غير معروف»
 * بدل ما يختفي أو يتوزع بالتخمين.
 */
export default function ProfitRollupsSection({ rollups = null }) {
  const t = useOptionalT();
  if (!rollups) return null;
  const draw = (cut) =>
    profitRollupColumns(cut, t).map((c) => ({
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

  return (
    <div className="space-y-4">
      {/* A cut with a single row only repeats the totals row under a new title (one
          branch, one size): it adds no comparison, so it is not drawn. */}
      {CUTS.filter((cut) => (rollups[cut.rowsKey] ?? []).length > 1).map((cut) => (
        <ReportTable
          key={cut.key}
          title={localize(t, cut.titleKey, cut.title)}
          description={
            cut.key === "branch"
              ? localize(t, "cashier.reports.rollupBranchDesc", "الفرع هو المخزن الذي خرج منه البيع، والفاتورة التي خرجت من أكثر من فرع تُقسَّم بعدد القطع")
              : localize(t, "cashier.reports.rollupDesc", "نفس أرقام جدول الأصناف مجمعة، الأعلى ربحًا الأول")
          }
          columns={draw(cut.key)}
          rows={rollups[cut.rowsKey]}
          totals={profitRollupTotalsRow(rollups.totals, t)}
          footnote={
            cut.key === "branch"
              ? localize(t, "cashier.reports.rollupBranchFootnote", "الهامش على الإيراد الذي تكلفته معروفة فقط، مثل جدول الأصناف.")
              : undefined
          }
        />
      ))}
    </div>
  );
}
