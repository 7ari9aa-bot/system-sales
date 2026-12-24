import { Eye } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { toMinor } from "@/cashier/api/money";
import { orderOwes } from "@/cashier/api/purchasingAdapter";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { PAYMENT_TONE, Pill, RECEIPT_TONE } from "./purchaseUi";

// ~40px rows: number+date stacked tight, supplier name opens the supplier
// profile, receipt and payment stay two separate pills, due date shows
// only when money is actually owed against it.
const TD = "px-2.5 py-1";
const TH = "h-8 px-2.5 py-0 text-[11px] font-semibold";
const NUM = "num text-[12px]";
const ARRIVED = ["received", "partially_received", "closed_short"];

export default function purchaseColumns({ onDetails, onSupplier, labels, t, todayIso }) {
  const arrivedWithSupplier = (r) => ARRIVED.includes(r.receipt) && r.supplierId;
  return [
    {
      key: "number", header: t("pur.colNumber", "رقم الفاتورة"), headerClassName: TH, className: TD,
      sortValue: (r) => r.date ?? "",
      render: (r) => (
        <span className="block leading-tight">
          <span className={`num block text-[12px] font-semibold ${r.receipt === "cancelled" ? "text-muted-foreground line-through" : "text-foreground"}`}>{r.number}</span>
          <span className="num block text-[11px] text-muted-foreground">{fmtDate(r.date)}</span>
        </span>
      ),
    },
    {
      key: "supplierName", header: t("pur.colSupplier", "المورد"), headerClassName: TH, className: TD,
      render: (r) =>
        r.supplierId && onSupplier ? (
          <button type="button" className="block max-w-[200px] truncate text-start text-[12px] font-semibold text-primary underline-offset-2 hover:underline"
            aria-label={t("pur.openSupplier", { name: r.supplierName, _fallback: "ملف المورد {name}" })}
            onClick={(e) => { e.stopPropagation(); onSupplier(r); }}>
            {r.supplierName}
          </button>
        ) : (
          <span className="block max-w-[200px] truncate text-[12px] text-muted-foreground">{r.supplierName}</span>
        ),
    },
    { key: "items", header: t("pur.colLines", "البنود"), headerClassName: TH, className: TD, sortable: false, align: "center",
      render: (r) => <span className={NUM}>{fmtInt(r.items.length)}</span> },
    { key: "pieces", header: t("pur.colPieces", "القطع"), headerClassName: TH, className: TD, align: "center",
      render: (r) => <span className={`${NUM} font-semibold`}>{fmtInt(r.pieces)}</span> },
    { key: "total", header: t("pur.colTotal", "الإجمالي"), headerClassName: TH, className: TD, align: "end",
      sortValue: (r) => toMinor(r.total), render: (r) => <span className={`${NUM} font-semibold`}>{fmtMoney(r.total)}</span> },
    { key: "paid", header: t("pur.colPaid", "المدفوع"), headerClassName: TH, className: TD, align: "end",
      sortValue: (r) => toMinor(r.paid),
      render: (r) => (arrivedWithSupplier(r) ? <span className={`${NUM} text-success`}>{fmtMoney(r.paid)}</span> : <span className={`${NUM} text-muted-foreground`}>—</span>) },
    { key: "balance", header: t("pur.colBalance", "المستحق"), headerClassName: TH, className: TD, align: "end",
      sortValue: (r) => toMinor(r.balance),
      render: (r) => (arrivedWithSupplier(r)
        ? <span className={toMinor(r.balance) > 0 ? `${NUM} font-bold text-primary` : `${NUM} text-muted-foreground`}>{fmtMoney(r.balance)}</span>
        : <span className={`${NUM} text-muted-foreground`}>—</span>) },
    { key: "dueDate", header: t("pur.colDue", "الاستحقاق"), headerClassName: TH, className: TD, align: "center",
      sortValue: (r) => r.dueDate ?? "9999",
      render: (r) => {
        if (!r.dueDate || !orderOwes(r)) return <span className={`${NUM} text-muted-foreground`}>—</span>;
        const overdue = todayIso && r.dueDate < todayIso;
        return <span className={`${NUM} text-[11px] ${overdue ? "font-bold text-destructive" : "text-muted-foreground"}`}>{fmtDate(r.dueDate)}</span>;
      } },
    { key: "receipt", header: t("pur.colReceipt", "الاستلام"), headerClassName: TH, className: TD, align: "center",
      render: (r) => <Pill tone={RECEIPT_TONE[r.receipt]}>{labels.receipt(r.receipt)}</Pill> },
    { key: "payment", header: t("pur.colPayment", "الدفع"), headerClassName: TH, className: TD, align: "center",
      render: (r) => (arrivedWithSupplier(r) ? <Pill tone={PAYMENT_TONE[r.payment]}>{labels.payment(r.payment)}</Pill> : <span className={`${NUM} text-muted-foreground`}>—</span>) },
    { key: "actions", header: "", headerClassName: TH, className: TD, sortable: false, align: "center",
      render: (r) => (
        <Button variant="ghost" className="h-8 px-2 text-[12px]"
          aria-label={t("pur.detailsLabel", { number: r.number, _fallback: "تفاصيل فاتورة {number}" })}
          onClick={(e) => { e.stopPropagation(); onDetails(r); }}>
          <Eye className="h-3.5 w-3.5" />
          {t("pur.details", "التفاصيل")}
        </Button>
      ) },
  ];
}
