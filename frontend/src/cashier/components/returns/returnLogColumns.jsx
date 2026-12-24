import { Link } from "react-router-dom";
import { CELL_ACCENT, CELL_MAIN, CELL_NUM, CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtDateTime, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { Printer } from "lucide-react";
import { conditionLabel } from "@/cashier/api/returnPlan";

// أعمدة سجل المرتجعات: الرقم والتاريخ، الفاتورة الأصلية، العميل، الكاشير، السبب، حالة القطع، الكمية، القيمة، إعادة طباعة المستند.
export default function returnLogColumns(t = (key, fallback) => fallback, onPrint = null) {
  return [
    {
      key: "number",
      header: t("cashier.returns.numberLabel", "رقم المرتجع"),
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span>
          <span className="block num text-[12px] font-semibold text-foreground">{r.number}</span>
          <span className={`mt-0.5 block num ${CELL_SUB}`}>{fmtDateTime(r.date)}</span>
        </span>
      ),
    },
    {
      key: "invoiceNumber",
      header: t("cashier.returns.originalInvoice", "الفاتورة الأصلية"),
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <Link to={`/cashier/sales/${r.saleReceiptId ?? ""}?shift=${encodeURIComponent(r.sessionId ?? "")}`} className="num text-[12px] font-semibold text-primary hover:underline">
          {r.invoiceNumber}
        </Link>
      ),
    },
    { key: "customerName", header: t("cashier.shared.customer", "العميل"), headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={`${CELL_MAIN} block max-w-[150px] truncate`} title={r.customerName}>{r.customerName}</span> },
    { key: "cashier", header: t("cashier.shared.cashier", "الكاشير"), headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={CELL_SUB}>{r.cashier}</span> },
    { key: "reason", header: t("cashier.returns.reason", "سبب الإرجاع"), headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={CELL_SUB}>{r.reason}</span> },
    { key: "conditions", header: t("cashier.returns.condition", "حالة القطع"), headerClassName: TH, className: TD, wrap: true, render: (r) => <span className={CELL_SUB}>{(r.conditions ?? []).map((c) => conditionLabel(c)).join("، ") || "—"}</span> },
    { key: "qty", header: t("cashier.returns.colQty", "الكمية"), headerClassName: TH, className: TD, align: "center", render: (r) => <span className={`${CELL_NUM} font-semibold`}>{fmtInt(r.qty)}</span> },
    { key: "amount", header: t("cashier.returns.log.colValue", "قيمة المرتجع"), headerClassName: TH, className: TD, align: "end", render: (r) => <span className={`${CELL_ACCENT} font-bold`}>{fmtMoney(r.amount)}</span> },
    ...(onPrint ? [{ key: "print", header: t("cashier.shared.print", "طباعة"), headerClassName: TH, className: TD, align: "center",
      render: (r) => (<button type="button" onClick={() => onPrint(r)} aria-label={t("cashier.returns.reprint", "إعادة طباعة مستند المرتجع")} className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border hover:bg-muted"><Printer className="h-3.5 w-3.5" /></button>) }] : []),
  ];
}