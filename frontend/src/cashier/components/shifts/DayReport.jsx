import ShiftProfile from "./ShiftProfile";
import { totalsOf } from "@/cashier/api/salesLog";
import { fmtDateTime, fmtInt, fmtMoney } from "@/cashier/lib/format";

/** The day's figures from the shift row and its invoices. Pure, so it is tested without React. */
export function dayReportFigures(shift, sales = []) {
  // `sales === null` means the invoices are not available (still loading, or the request failed):
  // everything built from them is unknown, not zero.
  const available = Array.isArray(sales);
  const { total, pieces } = available ? totalsOf(sales) : { total: null, pieces: null };
  const opening = Number(shift?.openingCash ?? 0);
  const returns = shift?.returnsTotal == null ? null : Number(shift.returnsTotal); // null: not loaded
  // Opening + invoices - returns, from the backend's own report. Nothing is counted at the drawer.
  const stored = shift?.closingBalance;
  const closing = stored != null ? Number(stored) : available && returns !== null ? opening + total - returns : null;
  return {
    available,
    invoices: available ? sales.length : null,
    pieces,
    total,
    opening,
    returns,
    closing,
    returnDocs: shift?.returnDocs ?? [],
    exchangeDocs: shift?.exchangeDocs ?? [],
    exchangeDifference: Number(shift?.exchangeDifference ?? 0),
    closed: shift?.status === "closed" || shift?.closedAt != null,
  };
}

function Row({ label, value, strong }) {
  return (
    <div className="flex items-center justify-between border-b border-border/70 py-2 text-sm last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className={`num ${strong ? "font-bold" : "font-medium"}`}>{value}</span>
    </div>
  );
}

function DocList({ title, docs, exchange = false }) {
  return (
    <div>
      <p className="mb-2 text-xs font-semibold text-muted-foreground">{title}</p>
      <div className="overflow-hidden rounded-xl border border-border">
        {docs.map((d) => (
          <div key={d.receipt_id} className="flex items-center justify-between border-b border-border/70 px-3 py-2.5 text-sm last:border-0">
            <span className="num font-bold text-[#d9600a]">{d.receipt_number}</span>
            <span className="num text-xs text-muted-foreground">{fmtDateTime(d.issued_at)}</span>
            <span className="num text-xs text-muted-foreground">{fmtInt(d.units)} قطعة</span>
            <span className="num font-bold">{exchange ? `${fmtMoney(Number(d.total))} ← ${fmtMoney(Number(d.new_total))}` : fmtMoney(Number(d.total))}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// تقرير اليوم: وقت الفتح والإغلاق، رصيد الدرج، عدد الفواتير وإجمالي المبيعات، وكل فاتورة تُفتح بالضغط عليها.

/** The day report is the shift profile (X/Z): one surface, no second dialog. */
export default ShiftProfile;
