import { Link } from "react-router-dom";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import { CELL_MAIN, CELL_NUM, CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtDateTime, fmtMoney } from "@/cashier/lib/format";
import { settlementOf } from "@/cashier/api/exchangesLog";
import { Printer } from "lucide-react";

// أعمدة سجل الاستبدال: الرقم والتاريخ، الفاتورة الأصلية، الصنف المرتجع، البديل، قيمتيهما، الفرق، والتسوية.
// الموظف وحالة المراجعة غير محفوظة في الباك فلا تُعرض؛ العميل محفوظ ويُعرض لأن البحث يعد به.
export default function exchangeLogColumns(onPrint = null) {
  return [
    {
      key: "number",
      header: "رقم الاستبدال",
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span>
          <span className="block num text-[12px] font-semibold text-foreground">{r.number}</span>
          <span className={`mt-0.5 block num ${CELL_SUB}`}>{fmtDateTime(r.date)} • {r.returnReceiptNumber}</span>
        </span>
      ),
    },
    {
      key: "invoiceNumber",
      header: "الفاتورة الأصلية",
      headerClassName: TH,
      className: TD,
      render: (r) => (
        r.invoiceId ? (
          <Link to={`/cashier/sales/${r.invoiceId}?shift=${encodeURIComponent(r.sessionId ?? "")}`} className="num text-[12px] font-semibold text-primary hover:underline">
            {r.invoiceNumber}
          </Link>
        ) : (
          <span className="num text-[12px] text-muted-foreground">{r.invoiceNumber}</span>
        )
      ),
    },
    { key: "customerName", header: "العميل", headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={`${CELL_MAIN} block max-w-[160px] truncate`} title={r.customerName}>{r.customerName}</span> },
    { key: "returnedItem", header: "الصنف المرتجع", headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={`${CELL_SUB} block max-w-[220px] truncate`} title={r.returnedItem}>{r.returnedItem}</span> },
    { key: "newItem", header: "الصنف البديل", headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={`${CELL_MAIN} block max-w-[220px] truncate font-medium`} title={r.newItem}>{r.newItem}</span> },
    { key: "returnedValue", header: "قيمة المستبدل", headerClassName: TH, className: TD, align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.returnedValue)}</span> },
    { key: "newValue", header: "قيمة البديل", headerClassName: TH, className: TD, align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.newValue)}</span> },
    {
      key: "difference",
      header: "الفرق",
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (r) => {
        const { difference } = settlementOf(r);
        const tone = difference > 0 ? "text-emerald-600" : difference < 0 ? "text-rose-600" : "text-foreground";
        const sign = difference > 0 ? `+${fmtMoney(difference)}` : difference < 0 ? `-${fmtMoney(Math.abs(difference))}` : fmtMoney(0);
        return <span className={`num font-bold ${tone}`}>{sign}</span>;
      },
    },
    { key: "settlement", header: "التسوية", headerClassName: TH, className: TD, render: (r) => <StatusBadge kind="settlement" value={settlementOf(r).kind} /> },
    ...(onPrint ? [{ key: "print", header: "طباعة", headerClassName: TH, className: TD, align: "center",
      render: (r) => (<button type="button" onClick={() => onPrint(r)} aria-label="إعادة طباعة مستند الاستبدال" className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border hover:bg-muted"><Printer className="h-3.5 w-3.5" /></button>) }] : []),
  ];
}