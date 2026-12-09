import { Pencil } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import SupplierHistoryButton from "@/cashier/components/suppliers/SupplierHistoryButton";
import { BTN } from "@/cashier/components/ui-kit/ledgerStyles";
import { CELL_ACCENT, CELL_EMPTY, CELL_MAIN, CELL_NUM, CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { toMinor } from "@/cashier/api/money";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";

// أعمدة جدول الموردين. الرصيد جاي من الخادم محسوب من المستندات وبعد خصم المرتجعات المقبولة، فبيتعرض زي ما هو.
// (خصم المرتجعات هنا مرة تانية كان هيخصمها مرتين.)
export default function supplierColumns({ onHistory, onEdit, canWrite = true, t = (k, f) => (typeof f === "string" ? f : f?._fallback ?? k) }) {
  return [
    {
      key: "name",
      header: "المورد",
      headerClassName: TH,
      className: TD,
      render: (s) => (
        <span>
          <span className="block max-w-[220px] truncate text-[12px] font-semibold text-foreground" title={s.name}>{s.name}</span>
          <span className={`mt-0.5 block max-w-[220px] truncate ${CELL_SUB}`} title={s.company}>{s.company}</span>
        </span>
      ),
    },
    { key: "agent", header: "المسؤول", headerClassName: TH, className: TD, render: (s) => <span className={CELL_MAIN}>{s.agent}</span> },
    {
      key: "phone",
      header: "الهاتف",
      headerClassName: TH,
      className: TD,
      render: (s) => <bdi className={CELL_NUM} dir="ltr">{s.phone || "—"}</bdi>,
    },
    {
      key: "city",
      header: "المدينة",
      headerClassName: TH,
      className: TD,
      render: (s) => <span className={CELL_SUB}>{s.city}</span>,
    },
    {
      key: "items",
      header: "عدد الأصناف",
      headerClassName: TH,
      className: TD,
      align: "center",
      render: (s) => <span className={`${CELL_NUM} font-semibold`}>{fmtInt(s.items)}</span>,
    },
    {
      key: "lastDeal",
      header: "آخر توريد",
      headerClassName: TH,
      className: TD,
      render: (s) => <span className={`${CELL_NUM} text-muted-foreground`}>{fmtDateLong(s.lastDeal)}</span>,
    },
    {
      key: "total",
      header: "إجمالي التوريد",
      headerClassName: TH,
      className: TD,
      align: "end",
      render: (s) => <span className={CELL_NUM}>{fmtMoney(s.total)}</span>,
    },
    {
      key: "balance",
      header: "المستحق للمورد",
      headerClassName: TH,
      className: TD,
      align: "end",
      sortValue: (s) => toMinor(s.balance),
      render: (s) => {
        const owed = toMinor(s.balance);
        return (
          <span>
            <span className={`block ${owed > 0 ? CELL_ACCENT : CELL_EMPTY}`}>{fmtMoney(s.balance)}</span>
            {owed < 0 && <span className={`mt-0.5 block ${CELL_SUB}`}>رصيد لصالح المحل</span>}
            {toMinor(s.credit) > 0 && <span className={`mt-0.5 block ${CELL_SUB}`}>مرتجعات مخصومة {fmtMoney(s.credit)}</span>}
          </span>
        );
      },
    },
    {
      key: "status",
      header: "الحالة",
      headerClassName: TH,
      className: TD,
      render: (s) => <StatusBadge kind="supplier" value={s.status} />,
    },
    {
      key: "history",
      header: "الإجراءات",
      headerClassName: TH,
      className: TD,
      sortable: false,
      align: "center",
      render: (s) => (
        <span className="inline-flex items-center gap-[3px]">
          <SupplierHistoryButton onClick={() => onHistory(s)} />
          {/* التعديل كان ميتًا: الحوار والهوك موجودين وزر يفتحهم مفيش (D-03). */}
          <Button
            className={BTN}
            disabled={!canWrite}
            title={canWrite ? t("sup.editLabel", { name: s.name, _fallback: "تعديل بيانات {name}" }) : t("sup.editNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تعديل الموردين")}
            aria-label={t("sup.editLabel", { name: s.name, _fallback: "تعديل بيانات {name}" })}
            data-testid={canWrite ? `supplier-edit-${s.id}` : undefined}
            onClick={() => onEdit?.(s)}
          >
            <Pencil />
            تعديل
          </Button>
        </span>
      ),
    },
  ];
}