import ReportTable from "@/cashier/components/reports/ReportTable";
import { CELL_MAIN, CELL_NUM, CELL_SUB } from "@/cashier/components/ui-kit/ledgerStyles";
import { summarizeTopProducts } from "@/cashier/api/salesReport";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// الأصناف الأكثر مبيعًا: مرتّبة بصافي الإيراد بعد خصم المرتجعات في الفترة نفسها.
// لا تكلفة ولا ربح هنا عمدًا: بند الفاتورة لا يحفظ التكلفة وقت البيع، وأي ربح يُحسب من تكلفة اليوم تخمين.
export default function ProductsReportSection({ rows }) {
  const t = useOptionalT();
  const sum = summarizeTopProducts(rows);

  // No rank column of its own: ReportTable already numbers the rows, and the rows arrive
  // ranked, so a second "#" column only repeated the same number (live review).
  const columns = [
    {
      key: "name",
      header: localize(t, "cashier.reports.col.item", "الصنف"),
      render: (r) => (
        <span>
          <span className={`block ${CELL_MAIN} font-semibold`}>{r.name}</span>
          {[r.detail, r.sku].filter(Boolean).length > 0 && (
            <span className={`mt-0.5 block num ${CELL_SUB}`}>{[r.detail, r.sku].filter(Boolean).join(" • ")}</span>
          )}
        </span>
      ),
    },
    { key: "sold", header: localize(t, "cashier.reports.col.sold", "المباع"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.sold)}</span> },
    { key: "returned", header: localize(t, "cashier.reports.col.returned", "المرتجع"), align: "center", render: (r) => <span className={`${CELL_NUM} ${r.returned ? "text-rose-600" : "text-muted-foreground"}`}>{r.returned ? fmtInt(r.returned) : "—"}</span> },
    { key: "qty", header: localize(t, "cashier.reports.col.netPieces", "الصافي (قطع)"), align: "center", render: (r) => <span className={`${CELL_NUM} font-semibold`}>{fmtInt(r.qty)}</span> },
    { key: "revenue", header: localize(t, "cashier.reports.col.netRevenue", "صافي الإيراد"), align: "end", render: (r) => <span className={`${CELL_NUM} font-semibold`}>{fmtMoney(r.revenue)}</span> },
  ];

  const totals = {
    name: localize(t, "cashier.reports.productsTotal", "إجمالي المعروض (أعلى 20)"),
    sold: fmtInt(sum.sold),
    returned: sum.returned ? fmtInt(sum.returned) : "—",
    qty: fmtInt(sum.qty),
    revenue: fmtMoney(sum.revenue),
  };

  return (
    <ReportTable
      title={localize(t, "cashier.reports.productsTitle", "الأصناف الأكثر مبيعًا")}
      description={localize(t, "cashier.reports.productsDesc", "مرتبة بصافي الإيراد بعد المرتجعات، وكل صف لون ومقاس. أعلى 20 صفًا.")}
      columns={columns}
      rows={rows}
      totals={totals}
    />
  );
}
