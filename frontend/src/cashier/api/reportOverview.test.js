import { describe, expect, it } from "vitest";
import {
  abbrevMoney, dailySeries, deltaPct, exactMoney, payablesAging, profitSummary, statementRows,
} from "./reportOverview";

describe("profitSummary / payablesAging shaping", () => {
  it("net profit is the server's figure, money stays exact", () => {
    const s = profitSummary({
      revenue: "1284567.89", cost: "872267.49", gross_profit: "412300.40",
      expenses: "68450.00", net_profit: "343850.40", margin_pct: "32.1",
      units_sold: 5876, units_without_cost: 0,
    });
    expect(s.netProfit).toBe(343850.4);
    expect(s.grossProfit - s.expenses).toBeCloseTo(s.netProfit, 2);
  });
  it("aging buckets sum and overdue excludes current/no-due-date", () => {
    const a = payablesAging({
      as_of: "2026-12-24",
      totals: { current: "210000.00", days_1_30: "149350.00", days_31_60: "0.00",
        days_61_90: "0.00", days_90_plus: "27900.00", no_due_date: "99000.00",
        total: "486250.00", due_next_7_days: "98750.00" },
      suppliers: [{ supplier_id: "s1", supplier_name: "شركة النيل للملابس الجاهزة والمنسوجات القطنية", total: "300000.00" }],
    });
    expect(a.total).toBe(486250);
    expect(a.overdue).toBe(177250);
    expect(a.suppliers[0].name).toContain("النيل");
  });
});

describe("deltaPct / statementRows", () => {
  it("no honest basis means null, never infinity or fake zero", () => {
    expect(deltaPct(100, 0)).toBeNull();
    expect(deltaPct(100, null)).toBeNull();
    expect(deltaPct(116.5, 100)).toBe(16.5);
    expect(deltaPct(-27019.4, 10000)).toBe(-370.2);
  });
  it("statement reads gross to net profit; without profit the cost rows are absent", () => {
    const sales = { gross: 1000, discount: 50, returns: 30, net: 920 };
    const profit = { cost: 600, grossProfit: 320, expenses: 70, netProfit: 250 };
    expect(statementRows({ sales, profit }).map((r) => r.key)).toEqual([
      "gross", "discounts", "returns", "netSales", "cogs", "grossProfit", "expenses", "netProfit",
    ]);
    expect(statementRows({ sales, profit: null }).map((r) => r.key)).toEqual([
      "gross", "discounts", "returns", "netSales",
    ]);
    const rows = statementRows({ sales, profit, prevSales: { gross: 800, discount: 40, returns: 20, net: 740 }, prevProfit: null });
    expect(rows.find((r) => r.key === "netSales").delta).toBe(24.3);
    expect(rows.find((r) => r.key === "netProfit").delta).toBeNull();
  });
});

describe("dailySeries / abbrev / exact", () => {
  it("aligns current and previous days, absent days are real zeros", () => {
    const s = dailySeries(
      [{ date: "2026-12-24", net: 254000 }],
      [{ date: "2026-12-17", net: 196000 }],
      { since: "2026-12-18", until: "2026-12-24", days: 7 },
      { since: "2026-12-11", until: "2026-12-17", days: 7 },
    );
    expect(s).toHaveLength(7);
    expect(s[6]).toEqual({ date: "2026-12-24", net: 254000, prevNet: 196000 });
    expect(s[0].net).toBe(0);
  });
  it("abbreviates only large card figures", () => {
    expect(abbrevMoney(1284567.89)).toEqual({ amount: "1.28", unit: "million" });
    expect(abbrevMoney(343850.4)).toEqual({ amount: "344", unit: "thousand" });
    expect(abbrevMoney(96420.1)).toBeNull();
    expect(exactMoney("343850.40")).toBe("343850.40");
    expect(exactMoney(-27019.4)).toBe("-27019.40");
  });
});
