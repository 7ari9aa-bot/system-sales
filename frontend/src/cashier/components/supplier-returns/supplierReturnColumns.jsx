import { Check, X } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { CELL_MAIN, CELL_NUM, CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { toMinor } from "@/cashier/api/money";
import { RETURN_STATUS_LABEL, SETTLEMENT_LABEL } from "@/cashier/api/purchasingAdapter";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";

const STATUS_TONE = {
  review: "bg-amber-50 text-amber-700 border-amber-200",
  accepted: "bg-emerald-50 text-emerald-700 border-emerald-200",
  partial: "bg-teal-50 text-teal-700 border-teal-200",
  rejected: "bg-rose-50 text-rose-700 border-rose-200",
  cancelled: "bg-stone-100 text-stone-500 border-stone-200",
};

function Pill({ tone, children }) {
  return <span className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold ${tone}`}>{children}</span>;
}

function statusText(r, t) {
  if (r.status === "partial") return `${RETURN_STATUS_LABEL.partial} ${fmtInt(r.acceptedQty)}/${fmtInt(r.qty)}`;
  if (r.status === "accepted" && r.settlement === "replace") {
    return r.replacementOrderId
      ? t("sret.replacementArrived", { number: r.replacementNumber ?? "", _fallback: "مقبول · وصل البديل {number}" })
      : t("sret.replacementAwaiting", "مقبول · بانتظار البديل");
  }
  return RETURN_STATUS_LABEL[r.status] ?? r.status;
}

// أثر المخزون: خرج عند التسجيل، ورجع للرف عند الرفض/الإلغاء، ورجع جزئيًا عند القبول الجزئي.
function stockEffect(r) {
  if (r.status === "rejected" || r.status === "cancelled")
    return <span className={`${CELL_NUM} text-stone-500`}>رجع للرف</span>;
  if (r.status === "partial")
    return <span className={`${CELL_NUM} font-semibold text-rose-600`}>−{fmtInt(r.acceptedQty)} خروج</span>;
  return <span className={`${CELL_NUM} font-semibold text-rose-600`}>−{fmtInt(r.qty)} خروج</span>;
}

// أعمدة جدول مرتجعات الموردين: أول عمود أقصى اليمين (الرقم)، والإجراءات أقصى الشمال.
export default function supplierReturnColumns({ onAccept, onReject, onDetails, busyId, canWrite = true, t = (k, f) => (typeof f === "string" ? f : f?._fallback ?? k) }) {
  return [
    {
      key: "number", header: t("sret.colNumber", "رقم المرتجع"), headerClassName: TH, className: TD,
      render: (r) => (
        <span>
          <span className="num block text-[12px] font-semibold text-foreground">{r.number}</span>
          <span className={`mt-0.5 block ${CELL_SUB}`}>{fmtDateLong(r.date)}</span>
        </span>
      ),
    },
    {
      key: "supplierName", header: t("sret.supplier", "المورد"), headerClassName: TH, className: TD,
      render: (r) => (
        <span>
          <span className="block max-w-[220px] truncate text-[12px] font-semibold text-foreground" title={r.supplierName}>{r.supplierName}</span>
          <span className={`mt-0.5 block ${CELL_SUB}`}>{r.orderId ? `فاتورة ${r.poNumber}` : t("sret.noInvoice", "بدون فاتورة")}</span>
        </span>
      ),
    },
    {
      key: "items", header: t("sret.colItems", "الأصناف"), headerClassName: TH, className: TD, sortable: false,
      render: (r) => {
        const first = r.items[0];
        return (
          <span>
            <span className="block max-w-[240px] truncate text-[12px] font-semibold text-foreground">
              {first ? [first.name, first.color, first.size].filter(Boolean).join(" — ") : "—"}
            </span>
            {r.items.length > 1 ? <span className={`mt-0.5 block ${CELL_SUB}`}>و{fmtInt(r.items.length - 1)} صنف آخر</span> : null}
          </span>
        );
      },
    },
    {
      key: "qty", header: t("sret.colQty", "الكمية"), headerClassName: TH, className: TD, align: "center",
      render: (r) => <span className={`${CELL_NUM} font-semibold`}>{fmtInt(r.qty)}</span>,
    },
    {
      key: "amount", header: t("sret.colAmount", "قيمة المرتجع"), headerClassName: TH, className: TD, align: "end",
      sortValue: (r) => toMinor(r.amount),
      // Only an ACCEPTED (or partially accepted) return is money; review is a claim, shown muted.
      render: (r) => (
        <span className={`num font-semibold ${r.status === "accepted" || r.status === "partial" ? "text-primary" : "text-muted-foreground"}`}>{fmtMoney(r.amount)}</span>
      ),
    },
    { key: "stockEffect", header: t("sret.colStock", "أثر المخزون"), headerClassName: TH, className: TD, sortable: false, align: "center", render: stockEffect },
    {
      key: "settlement", header: t("sret.settlement", "التسوية"), headerClassName: TH, className: TD,
      render: (r) => <span className={CELL_MAIN}>{SETTLEMENT_LABEL[r.settlement] ?? r.settlement}</span>,
    },
    {
      key: "status", header: t("sret.decision", "قرار المورد"), headerClassName: TH, className: TD, align: "center",
      render: (r) => <Pill tone={STATUS_TONE[r.status] ?? STATUS_TONE.cancelled}>{statusText(r, t)}</Pill>,
    },
    {
      key: "actions", header: t("sret.colActions", "إجراءات"), headerClassName: TH, className: TD, sortable: false, align: "end",
      render: (r) => (
        <span className="inline-flex items-center gap-1.5">
          <Button variant="outline" className="min-h-9 px-2.5 text-[11px]" onClick={(e) => { e.stopPropagation(); onDetails(r); }}>
            {t("sret.details", "التفاصيل")}
          </Button>
          {r.status === "review" ? (
            <>
              <Button className="min-h-9 px-2.5 text-[11px]" disabled={busyId === r.id || !canWrite}
                title={canWrite ? undefined : t("sret.decisionNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية قرار مرتجعات الموردين")}
                aria-label={t("sret.acceptLabel", { number: r.number, _fallback: "قبول مرتجع {number}" })}
                onClick={(e) => { e.stopPropagation(); onAccept(r); }}>
                <Check />{t("sret.accept", "قبول")}
              </Button>
              <Button variant="outline" className="min-h-9 px-2.5 text-[11px] text-rose-700" disabled={busyId === r.id || !canWrite}
                title={canWrite ? undefined : t("sret.decisionNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية قرار مرتجعات الموردين")}
                aria-label={t("sret.rejectLabel", { number: r.number, _fallback: "رفض مرتجع {number}" })}
                onClick={(e) => { e.stopPropagation(); onReject(r); }}>
                <X />{t("sret.reject", "رفض")}
              </Button>
            </>
          ) : null}
        </span>
      ),
    },
  ];
}
