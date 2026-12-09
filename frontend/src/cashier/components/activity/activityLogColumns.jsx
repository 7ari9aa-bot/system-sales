import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import { CELL_SUB, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { ACTIVITY_TYPES, fmtDateTime, fmtInt, fmtMoneyOrDash } from "@/cashier/lib/format";
import { localize } from "@/cashier/lib/reportText";

// أعمدة سجل العمليات: العملية ومستندها، التفاصيل، القيمة، الموظف، والتاريخ.
export default function activityLogColumns(t) {
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  return [
    {
      key: "type",
      header: L("col.operation", "العملية"),
      headerClassName: TH,
      className: TD,
      render: (r) => (
        <span className="flex items-center gap-[3px]">
          <StatusBadge kind="activity" value={r.type} label={localize(t, `cashier.activity.type.${r.type}`, ACTIVITY_TYPES[r.type]?.label ?? r.type)} />
          <span className="num text-[11px] text-muted-foreground">{r.doc}</span>
        </span>
      ),
    },
    {
      key: "details",
      header: L("col.details", "التفاصيل"),
      headerClassName: TH,
      className: TD,
      render: (r) => <span className="block max-w-[420px] text-xs text-foreground">{r.details}</span>,
    },
    {
      key: "amount",
      header: L("col.value", "القيمة"),
      headerClassName: TH,
      className: TD,
      // حركة المخزون كمية قطع وليست فلوسًا، فلا تُعرض بعملة.
      // وردية اتقفلت من غير عدّ نقدي ملهاش قيمة: «—» مش «0.00» اللي بيبان كأنه مبلغ حقيقي.
      render: (r) =>
        r.quantity != null ? (
          <span className="num text-xs text-foreground">{L("pieces", "{n} قطعة", { n: fmtInt(r.quantity) })}</span>
        ) : (
          <span className="num text-xs text-foreground">{fmtMoneyOrDash(r.amount)}</span>
        ),
    },
    {
      key: "employee",
      header: L("col.employee", "الموظف"),
      headerClassName: TH,
      className: TD,
      render: (r) => <span className="text-xs text-foreground">{r.employee || "—"}</span>,
    },
    { key: "date", header: L("col.datetime", "التاريخ والوقت"), headerClassName: TH, className: TD, render: (r) => <span className="num text-xs text-foreground">{fmtDateTime(r.date)}</span> },
  ];
}