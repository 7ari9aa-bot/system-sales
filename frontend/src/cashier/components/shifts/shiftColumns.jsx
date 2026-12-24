import { Eye, FileText, LockKeyhole } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import { BTN, BTN_PRIMARY, CELL_ACCENT, CELL_EMPTY, CELL_MAIN, CELL_NUM, CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtDate, fmtMoney, fmtMoneyDeduction, fmtMoneyOrDash, fmtTime } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";
import { tillLabel } from "@/cashier/components/pos/WorkingSessionGate";

// لون الفرق: مطابق، زيادة، أو عجز.
function differenceTone(value) {
  if (value === 0) return "text-success";
  return value > 0 ? "text-info" : "text-destructive";
}

// أعمدة جدول الورديات: الفتح والإغلاق، الأرصدة، المتوقع والفعلي والفرق.
export default function shiftColumns({ onClose, onDetails, onReport }) {
  return [
    {
      key: "number",
      header: "الوردية",
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span>
          <span className="block num text-[12px] font-semibold text-foreground"><bdi>{r.number}</bdi></span>
          <span className={`mt-0.5 block ${CELL_SUB}`}>{[r.employee, tillLabel({ name: r.registerName })].filter(Boolean).join(" • ")}</span>
        </span>
      ),
    },
    {
      key: "date",
      header: "الفتح والإغلاق",
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span className="block">
          <span className={`block ${CELL_MAIN}`}>
            {fmtDate(r.date)} • {fmtTime(r.date)}
          </span>
          <span className={`mt-0.5 block ${CELL_SUB}`}>{r.closedAt ? `إغلاق ${fmtDate(r.closedAt)} • ${fmtTime(r.closedAt)}` : "لم تُغلق بعد"}</span>
        </span>
      ),
    },
    {
      key: "status",
      header: "الحالة",
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span className="flex flex-wrap items-center gap-1">
          <StatusBadge kind="shift" value={r.status} />
          {r.forceClosed ? (
            <span className="rounded bg-destructive/10 px-1.5 py-0.5 text-[10px] font-bold text-destructive">قسري</span>
          ) : null}
          {r.reopenCount ? (
            <span className="rounded bg-warning/10 px-1.5 py-0.5 text-[10px] font-bold text-warning">أُعيد فتحها {r.reopenCount}</span>
          ) : null}
        </span>
      ),
    },
    { key: "openingCash", header: "رصيد البداية", headerClassName: TH, className: TD, align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoney(r.openingCash)}</span> },
    { key: "salesTotal", header: "المبيعات قبل المرتجعات", headerClassName: TH, className: TD, align: "end", render: (r) => <span className={CELL_NUM}>{fmtMoneyOrDash(r.salesTotal)}</span> },
    {
      key: "returnsTotal",
      header: "المرتجعات",
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (r) => <span className={`${CELL_NUM} text-destructive`}>{r.returnsTotal == null ? "—" : fmtMoneyDeduction(r.returnsTotal)}</span>,
    },
    { key: "closingBalance", header: "الرصيد الدفتري لنهاية اليوم", headerClassName: TH, className: TD, align: "end", render: (r) => <span className={CELL_ACCENT}>{fmtMoneyOrDash(r.closingBalance)}</span> },
    {
      key: "variance",
      header: "فرق الدرج",
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (r) =>
        r.variance == null ? (
          <span className={CELL_EMPTY}>{r.status === "closed" ? "لم يُعدّ" : "—"}</span>
        ) : (
          <span className={`${CELL_NUM} font-bold ${differenceTone(r.variance)}`}>
            {r.variance === 0 ? "مطابق" : fmtMoney(r.variance)}
          </span>
        ),
    },
    {
      key: "actions",
      header: "إجراءات",
      headerClassName: TH,
      className: TD,
      sortable: false,
      align: "center",
      render: (r) => (
        <span className="flex flex-wrap items-center justify-center gap-3">
          <Button className={BTN} onClick={() => onReport(r)}>
            <FileText />
            ملف الوردية
          </Button>
          {r.status === "open" ? (
            <Button className={BTN_PRIMARY} onClick={() => onClose(r)}>
              <LockKeyhole />
              إغلاق الوردية
            </Button>
          ) : null}
        </span>
      ),
    },
  ];
}