import ReportTable, { ReportEmptyState } from "@/cashier/components/reports/ReportTable";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { toMinor } from "@/cashier/api/money";

/**
 * عهدة الكاشير — per cashier over the page period, from the server's
 * custody report (shifts closed in the period, biggest shortage first).
 * Names come from the shop's member list; an id nobody can name stays
 * "unknown cashier", never a made-up name. Money figures are the
 * server's strings, formatted — nothing is re-summed here except the
 * totals row, which adds the rows shown.
 */
export default function CashierCustodySection({ rows = [], names = {} }) {
  const t = useOptionalT();
  const L = (key, ar) => localize(t, `cashier.reports.${key}`, ar);
  const list = (rows ?? []).map((r) => ({
    ...r,
    id: r.cashier_user_id ?? "unknown",
    cashier: (r.cashier_user_id && names[r.cashier_user_id]) || L("unknownCashier", "كاشير غير معروف"),
  }));

  if (list.length === 0) {
    return (
      <ReportEmptyState
        title={L("custodyTitle", "عهدة الكاشير")}
        description={L("custodyDesc", "لكل كاشير في الفترة: الورديات المقفلة، النقد المتوقع والمعدود، والعجز والزيادة. الأكبر عجزاً أولاً.")}
        message={L("custodyEmpty", "لا ورديات مقفلة في هذه الفترة.")}
        columns={["cashier", "shifts", "countedShifts", "expectedCash", "countedCash", "netVariance", "shortage", "overage", "varianceShifts", "approvedVariances"].map((key) => ({ key, header: L(`col.${key}`, key) }))}
      />
    );
  }

  const sum = (key) => list.reduce((s, r) => s + toMinor(r[key]), 0) / 100;
  const sumInt = (key) => list.reduce((s, r) => s + (Number(r[key]) || 0), 0);
  const money = (key) => ({ key, header: L(`col.${key}`, key), align: "end", render: (r) => fmtMoney(r[key]) });
  const count = (key) => ({ key, header: L(`col.${key}`, key), align: "center", render: (r) => fmtInt(r[key]) });

  return (
    <ReportTable
      title={L("custodyTitle", "عهدة الكاشير")}
      description={L("custodyDesc", "لكل كاشير في الفترة: الورديات المقفلة، النقد المتوقع والمعدود، والعجز والزيادة. الأكبر عجزاً أولاً.")}
      columns={[
        { key: "cashier", header: L("col.cashier", "الكاشير"), render: (r) => <span className="font-semibold">{r.cashier}</span> },
        count("shifts"),
        count("countedShifts"),
        money("expectedCash"),
        money("countedCash"),
        {
          key: "netVariance",
          header: L("col.netVariance", "صافي الفرق"),
          align: "end",
          render: (r) => (
            <span className={toMinor(r.net_variance) < 0 ? "font-bold text-[var(--ds-danger)]" : toMinor(r.net_variance) > 0 ? "font-bold text-[var(--ds-success)]" : ""}>
              {fmtMoney(r.net_variance)}
            </span>
          ),
        },
        {
          key: "shortage",
          header: L("col.shortage", "العجز"),
          align: "end",
          render: (r) => (
            <span className={toMinor(r.shortage_total) > 0 ? "font-bold text-[var(--ds-danger)]" : ""}>{fmtMoney(r.shortage_total)}</span>
          ),
        },
        money("overage"),
        count("varianceShifts"),
        count("approvedVariances"),
      ]}
      rows={list.map((r) => ({
        ...r,
        countedShifts: r.counted_shifts,
        expectedCash: r.expected_cash,
        countedCash: r.counted_cash,
        overage: r.overage_total,
        varianceShifts: r.shifts_with_variance,
        approvedVariances: r.approved_variances,
      }))}
      totals={{
        shifts: fmtInt(sumInt("shifts")),
        countedShifts: fmtInt(sumInt("counted_shifts")),
        expectedCash: fmtMoney(sum("expected_cash")),
        countedCash: fmtMoney(sum("counted_cash")),
        netVariance: fmtMoney(sum("net_variance")),
        shortage: fmtMoney(sum("shortage_total")),
        overage: fmtMoney(sum("overage_total")),
        varianceShifts: fmtInt(sumInt("shifts_with_variance")),
        approvedVariances: fmtInt(sumInt("approved_variances")),
      }}
    />
  );
}
