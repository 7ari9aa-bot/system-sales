import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import ReportTable from "@/cashier/components/reports/ReportTable";
import { CELL_ACCENT, CELL_MAIN, CELL_NUM } from "@/cashier/components/ui-kit/ledgerStyles";
import { zReportTotals } from "@/cashier/components/reports/zReportTotals";
import { SHIFT_STATUS, fmtDateTime, fmtInt, fmtMoney, fmtMoneyDeduction, fmtMoneyOrDash } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// تقرير Z (إغلاق اليوم): ملخص كل يوم في صف واحد، يسجّل ما حدث دون جرد للدرج.
// الرصيد الدفتري لنهاية اليوم = رصيد البداية + الفواتير بكل طرق الدفع − المرتجعات (يحسبه الباك إند؛ لا يشمل المصروفات والحركات اليدوية، وليس جردًا للدرج).
export default function ZReportSection({ rows }) {
  const t = useOptionalT();
  const closed = rows.filter((r) => r.status === "closed");
  const open = rows.filter((r) => r.status === "open");

  const totals = zReportTotals(rows);

  const columns = [
    {
      key: "number",
      header: localize(t, "cashier.reports.col.shift", "الوردية"),
      render: (r) => (
        <div>
          <span className={CELL_MAIN}>{r.number}</span>
          {/* The shift name already carries its date and time; repeating the date under it
              only duplicated it (live review). Who ran the shift is the new fact. */}
          <span className="block text-[10.5px] text-muted-foreground">{r.employee}</span>
        </div>
      ),
    },
    {
      key: "status",
      header: localize(t, "cashier.reports.col.state", "الحالة"),
      render: (r) => (
        <span className={r.status === "open" ? "text-[12px] text-amber-600" : CELL_MAIN}>
          {localize(t, `cashier.reports.shift.${r.status}`, SHIFT_STATUS[r.status]?.label ?? r.status)}
          {/* Date AND time, in shop time: a shift closed after midnight must not read as
              closed earlier the same day, and the browser zone is not the shop zone. */}
          {r.closedAt && <span className="num block text-[10.5px] text-muted-foreground">{fmtDateTime(r.closedAt)}</span>}
        </span>
      ),
    },
    { key: "invoices", header: localize(t, "cashier.reports.col.invoices", "الفواتير"), align: "center", render: (r) => <span className={CELL_NUM}>{r.invoices == null ? "—" : fmtInt(r.invoices)}</span> },
    { key: "openingCash", header: localize(t, "cashier.reports.col.openingCash", "رصيد البداية"), align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.openingCash)}</span> },
    { key: "salesTotal", header: localize(t, "cashier.reports.col.invoicesTotal", "إجمالي الفواتير (بعد الخصم)"), align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoneyOrDash(r.salesTotal)}</span> },
    { key: "returnsTotal", header: localize(t, "cashier.reports.col.returns", "المرتجعات"), align: "end", render: (r) => <span className={`${CELL_NUM} text-rose-600`}>{r.returnsTotal == null ? "—" : fmtMoneyDeduction(r.returnsTotal)}</span> },
    { key: "exchangeDifference", header: localize(t, "cashier.reports.col.exchangeDiff", "فرق الاستبدال"), align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.exchangeDifference)}</span> },
    { key: "closingBalance", header: localize(t, "cashier.reports.col.closingBalance", "الرصيد الدفتري لنهاية اليوم"), align: "end", render: (r) => <span className={CELL_ACCENT}>{fmtMoneyOrDash(r.closingBalance)}</span> },
  ];

  const footTotals = {
    number: localize(t, "cashier.reports.total", "الإجمالي"),
    status: "",
    invoices: fmtInt(totals.invoices),
    // Opening balances of different days do not add up to anything: a dash, not a blank
    // that reads as a missing figure and not a sum that invents one.
    openingCash: "—",
    salesTotal: fmtMoney(totals.salesTotal),
    returnsTotal: fmtMoney(totals.returnsTotal),
    exchangeDifference: fmtMoney(totals.exchangeDifference),
    closingBalance: "—",
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between border border-b-0 border-border rounded-2xl border border-border bg-card shadow-card px-3.5 py-2 print:hidden">
        <p className="text-[11px] text-muted-foreground">
          {open.length > 0 ? localize(t, "cashier.reports.zOpenDays", "ورديات مفتوحة: {n} — أرقامها مبدئية حتى تُغلق.", { n: fmtInt(open.length) }) : localize(t, "cashier.reports.zAllClosed", "كل الورديات في الفترة مغلقة.")}
        </p>
        <Button variant="outline" size="sm" className="h-7 gap-3 text-[11px]" onClick={() => window.print()}>
          <Printer className="h-3.5 w-3.5" />
          {localize(t, "cashier.reports.zPrint", "طباعة التقرير")}
        </Button>
      </div>

      <ReportTable
        title={localize(t, "cashier.reports.zTitle", "إغلاق اليوم (Z)")}
        description={localize(t, "cashier.reports.zDesc", "لكل يوم: البداية، الفواتير، المرتجعات، فرق الاستبدال، والرصيد الدفتري (بداية + فواتير − مرتجعات)")}
        columns={columns}
        rows={rows}
        totals={footTotals}
        footnote={localize(t, "cashier.reports.zFootnote", "الورديات: {total} • المغلقة: {closed} • فرق الاستبدال محسوب داخل إجمالي الفواتير والمرتجعات، ويُعرض هنا للتوضيح فقط — لا تُضِفه مرة أخرى", { total: fmtInt(rows.length), closed: fmtInt(closed.length) })}
      />
    </div>
  );
}
