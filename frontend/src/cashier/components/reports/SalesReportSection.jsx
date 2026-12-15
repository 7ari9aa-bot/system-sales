import ReportTable from "@/cashier/components/reports/ReportTable";
import { CELL_ACCENT, CELL_MAIN, CELL_NUM } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { summarizeSales } from "@/cashier/api/salesReport";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


const EMPTY = { invoices: 0, pieces: 0, gross: 0, discount: 0, returns: 0, net: 0 };

// تقرير المبيعات اليومية: كل يوم في صف واحد مع الخصومات والمرتجعات والصافي.
export default function SalesReportSection({ rows }) {
  const t = useOptionalT();
  // Minor-unit sums (summarizeSales), same arithmetic as the stats strip:
  // float addition here drifted a piastre from the page totals.
  const sum = { ...EMPTY, ...summarizeSales(rows) };

  const columns = [
    { key: "date", header: localize(t, "cashier.reports.col.date", "التاريخ"), render: (r) => <span className={CELL_MAIN}>{fmtDate(r.date)}</span> },
    { key: "invoices", header: localize(t, "cashier.reports.col.invoices", "عدد الفواتير"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.invoices)}</span> },
    { key: "pieces", header: localize(t, "cashier.reports.col.piecesSold", "القطع المباعة"), align: "center", render: (r) => <span className={CELL_NUM}>{fmtInt(r.pieces)}</span> },
    { key: "gross", header: localize(t, "cashier.reports.col.grossBeforeDiscount", "الإجمالي قبل الخصم"), align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.gross)}</span> },
    { key: "discount", header: localize(t, "cashier.reports.col.discounts", "الخصومات"), align: "end", render: (r) => <span className={`${CELL_NUM} text-amber-600`}>{fmtMoney(r.discount)}</span> },
    { key: "returns", header: localize(t, "cashier.reports.col.returns", "المرتجعات"), align: "end", render: (r) => <span className={`${CELL_NUM} text-rose-600`}>{fmtMoney(r.returns)}</span> },
    { key: "net", header: localize(t, "cashier.reports.col.netSales", "صافي المبيعات"), align: "end", render: (r) => <span className={CELL_ACCENT}>{fmtMoney(r.net)}</span> },
  ];

  const totals = {
    date: localize(t, "cashier.reports.total", "الإجمالي"),
    invoices: fmtInt(sum.invoices),
    pieces: fmtInt(sum.pieces),
    gross: fmtMoney(sum.gross),
    discount: fmtMoney(sum.discount),
    returns: fmtMoney(sum.returns),
    net: fmtMoney(sum.net),
  };

  return (
    <ReportTable
      title={localize(t, "cashier.reports.salesTitle", "تقرير المبيعات اليومية")}
      description={localize(t, "cashier.reports.salesDesc", "مبيعات كل يوم بعد خصم المرتجعات المسجلة في نفس اليوم")}
      columns={columns}
      rows={rows}
      totals={totals}
      footnote={localize(t, "cashier.reports.salesFootnote", "عدد الأيام: {days} • متوسط قيمة الفاتورة: {avg} • الإجمالي قبل الخصم − الخصومات = ما دُفع عند الكاشير قبل المرتجعات، وهو نفس رقم «إجمالي الفواتير (بعد الخصم)» في تقرير Z لنفس الفترة والورديات المغلقة، وقبل الشحن والضريبة إن وُجدا", { days: fmtInt(rows.length), avg: fmtMoney(sum.invoices ? sum.net / sum.invoices : 0) })}
    />
  );
}