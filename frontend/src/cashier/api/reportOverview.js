/**
 * Period overview ("ملخص الفترة"): the comprehensive report the owner opens
 * first. Every figure comes from a real read model — sales by shop day,
 * the profit summary (gross − recorded expenses = net), supplier payables
 * aging, top products. This file only shapes those answers and does the
 * comparison arithmetic in integer minor units, never float money.
 */
import { fromMinor } from "./money";
import { signedMinor, signedMoney } from "./profitReport";

const money = (v) => signedMoney(v ?? "0");

/** GET /reports/profit — gross profit, expenses, net profit for the range. */
export function profitSummary(api) {
  if (!api) return null;
  return {
    revenue: money(api.revenue),
    cost: money(api.cost),
    grossProfit: money(api.gross_profit),
    expenses: money(api.expenses),
    netProfit: money(api.net_profit),
    margin: api.margin_pct == null ? null : Number(api.margin_pct),
    unitsSold: Number(api.units_sold ?? 0),
    unitsWithoutCost: Number(api.units_without_cost ?? 0),
  };
}

export const AGING_BUCKETS = [
  "current",
  "days_1_30",
  "days_31_60",
  "days_61_90",
  "days_90_plus",
  "no_due_date",
];

/** GET /supplier-payments/aging — what is owed to suppliers, by lateness. */
export function payablesAging(api) {
  if (!api) return null;
  const totals = api.totals ?? {};
  const buckets = AGING_BUCKETS.map((key) => ({ key, amount: money(totals[key]) }));
  const overdueMinor = ["days_1_30", "days_31_60", "days_61_90", "days_90_plus"].reduce(
    (sum, key) => sum + signedMinor(totals[key] ?? "0"),
    0,
  );
  const suppliers = (api.suppliers ?? [])
    .map((s) => ({ id: s.supplier_id, name: s.supplier_name ?? "", total: money(s.total) }))
    .filter((s) => s.total !== 0)
    .sort((a, b) => Math.abs(b.total) - Math.abs(a.total));
  return {
    asOf: api.as_of ?? null,
    total: money(totals.total),
    overdue: Number(fromMinor(overdueMinor)),
    dueNext7: money(totals.due_next_7_days),
    buckets,
    suppliers,
  };
}

/**
 * Change vs the previous period as a percentage, or null when there is no
 * honest basis (previous is zero/absent — "لا مقارنة", never ∞ or a fake 0).
 */
export function deltaPct(current, previous) {
  if (previous === null || previous === undefined) return null;
  const prev = signedMinor(previous);
  if (prev === 0) return null;
  const cur = signedMinor(current ?? 0);
  return Math.round(((cur - prev) / Math.abs(prev)) * 1000) / 10;
}

/**
 * The period statement rows, in the order a trader reads his book:
 * gross → discounts → returns → net sales → COGS → gross profit →
 * expenses → net profit. `profit` may be null (owner-only gate): the rows
 * that need cost are then absent, never zero-filled.
 */
export function statementRows({ sales, profit, prevSales = null, prevProfit = null }) {
  const rows = [
    { key: "gross", value: sales.gross, prev: prevSales?.gross ?? null },
    { key: "discounts", value: -sales.discount, prev: prevSales ? -prevSales.discount : null },
    { key: "returns", value: -sales.returns, prev: prevSales ? -prevSales.returns : null },
    { key: "netSales", value: sales.net, prev: prevSales?.net ?? null, total: true },
  ];
  if (profit) {
    rows.push(
      { key: "cogs", value: -profit.cost, prev: prevProfit ? -prevProfit.cost : null },
      { key: "grossProfit", value: profit.grossProfit, prev: prevProfit?.grossProfit ?? null, total: true },
      { key: "expenses", value: -profit.expenses, prev: prevProfit ? -prevProfit.expenses : null },
      { key: "netProfit", value: profit.netProfit, prev: prevProfit?.netProfit ?? null, net: true },
    );
  }
  return rows.map((r) => ({ ...r, delta: deltaPct(r.value, r.prev) }));
}

/** Daily net series aligned current vs previous, for the chart card. */
export function dailySeries(rows = [], prevRows = [], range, prevRange) {
  const byDate = new Map(rows.map((r) => [r.date, r.net]));
  const prevByDate = new Map(prevRows.map((r) => [r.date, r.net]));
  const days = [];
  if (!range) return days;
  const start = Date.parse(`${range.since}T00:00:00Z`);
  const prevStart = prevRange ? Date.parse(`${prevRange.since}T00:00:00Z`) : null;
  for (let i = 0; i < range.days; i += 1) {
    const key = new Date(start + i * 86_400_000).toISOString().slice(0, 10);
    const prevKey = prevStart === null
      ? null
      : new Date(prevStart + i * 86_400_000).toISOString().slice(0, 10);
    days.push({ date: key, net: byDate.get(key) ?? 0, prevNet: prevKey ? (prevByDate.get(prevKey) ?? 0) : null });
  }
  return days;
}

/** Abbreviated card figure: {amount, unit} or null (caller shows exact).
 *  The unit word itself is dictionary text in the component, not here. */
export function abbrevMoney(value) {
  const n = Number(value) || 0;
  const abs = Math.abs(n);
  if (abs >= 1_000_000) {
    return { amount: (n / 1_000_000).toLocaleString("en-US", { maximumFractionDigits: 2 }), unit: "million" };
  }
  if (abs >= 100_000) {
    return { amount: Math.round(n / 1000).toLocaleString("en-US"), unit: "thousand" };
  }
  return null;
}

/** Exact two-place text for CSV cells (a number a spreadsheet can sum). */
export const exactMoney = (value) => Number(fromMinor(signedMinor(value ?? 0))).toFixed(2);

