import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import ReportTable from "@/cashier/components/reports/ReportTable";
import { CELL_ACCENT, CELL_MAIN, CELL_NUM } from "@/cashier/components/ui-kit/ledgerStyles";
import { zReportTotals } from "@/cashier/components/reports/zReportTotals";
import { SHIFT_STATUS, fmtDate, fmtInt, fmtMoney, fmtMoneyDeduction, fmtMoneyOrDash, fmtTime } from "@/cashier/lib/format";

// تقرير Z (إغلاق اليوم): ملخص كل يوم في صف واحد، يسجّل ما حدث دون جرد للدرج.
// الرصيد الدفتري لنهاية اليوم = رصيد البداية + الفواتير بكل طرق الدفع − المرتجعات (يحسبه الباك إند؛ لا يشمل المصروفات والحركات اليدوية، وليس جردًا للدرج).
export default function ZReportSection({ rows }) {
  const closed = rows.filter((r) => r.status === "closed");
  const open = rows.filter((r) => r.status === "open");

  const totals = zReportTotals(rows);

  const columns = [
    {
      key: "number",
      header: "الوردية",
      render: (r) => (
        <div>
          <span className={CELL_MAIN}>{r.number}</span>
          <span className="num block text-[10.5px] text-[#7A766C]">
            {fmtDate(r.date)} • {r.employee}
          </span>
        </div>
      ),
    },
    {
      key: "status",
      header: "الحالة",
      render: (r) => (
        <span className={r.status === "open" ? "text-[12px] text-amber-600" : CELL_MAIN}>
          {SHIFT_STATUS[r.status]?.label ?? r.status}
          {r.closedAt && <span className="num block text-[10.5px] text-[#7A766C]">{fmtTime(r.closedAt)}</span>}
        </span>
      ),
    },
    { key: "invoices", header: "الفواتير", align: "center", render: (r) => <span className={CELL_NUM}>{r.invoices == null ? "—" : fmtInt(r.invoices)}</span> },
    { key: "openingCash", header: "رصيد البداية", align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.openingCash)}</span> },
    { key: "salesTotal", header: "إجمالي الفواتير (بعد الخصم)", align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoneyOrDash(r.salesTotal)}</span> },
    { key: "returnsTotal", header: "المرتجعات", align: "end", render: (r) => <span className={`${CELL_NUM} text-rose-600`}>{r.returnsTotal == null ? "—" : fmtMoneyDeduction(r.returnsTotal)}</span> },
    { key: "exchangeDifference", header: "فرق الاستبدال", align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.exchangeDifference)}</span> },
    { key: "closingBalance", header: "الرصيد الدفتري لنهاية اليوم", align: "end", render: (r) => <span className={CELL_ACCENT}>{fmtMoneyOrDash(r.closingBalance)}</span> },
  ];

  const footTotals = {
    number: "الإجمالي",
    invoices: fmtInt(totals.invoices),
    salesTotal: fmtMoney(totals.salesTotal),
    returnsTotal: fmtMoney(totals.returnsTotal),
    exchangeDifference: fmtMoney(totals.exchangeDifference),
    closingBalance: "—",
  };

  return (
    <div className="space-y-0">
      <div className="flex items-center justify-between border border-b-0 border-[#DED8CD] bg-white px-3.5 py-2 print:hidden">
        <p className="text-[11px] text-[#7A766C]">
          {open.length > 0
            ? `يوجد ${fmtInt(open.length)} يوم مفتوح: أرقامه مبدئية حتى يُغلق.`
            : "كل الورديات في الفترة مغلقة."}
        </p>
        <Button variant="outline" size="sm" className="h-7 gap-1.5 text-[11px]" onClick={() => window.print()}>
          <Printer className="h-3.5 w-3.5" />
          طباعة التقرير
        </Button>
      </div>

      <ReportTable
        title="تقرير Z — إغلاق الأيام"
        description="لكل يوم: البداية، الفواتير، المرتجعات، فرق الاستبدال، والرصيد الدفتري (بداية + فواتير − مرتجعات)"
        columns={columns}
        rows={rows}
        totals={footTotals}
        footnote={`الورديات: ${fmtInt(rows.length)} • المغلقة: ${fmtInt(closed.length)} • فرق الاستبدال محسوب داخل إجمالي الفواتير والمرتجعات، ويُعرض هنا للتوضيح فقط — لا تُضِفه مرة أخرى`}
      />
    </div>
  );
}
