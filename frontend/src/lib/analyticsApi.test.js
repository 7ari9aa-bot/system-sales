import { describe, expect, it } from "vitest";
import { normalizeCardsResponse, normalizeMetric } from "./analyticsApi";

describe("normalizeMetric", () => {
  it("keeps value/n/coverage/comparison/definition/freshness/warnings", () => {
    const m = normalizeMetric({
      id: "gross_profit", value: "12500.50", unit: "currency", n: 214,
      coverage: 77, comparison: { delta_pct: 8.25, delta_abs: 950 },
      definition: { ar: "الربح بعد التكلفة", en: "Profit after cost" },
      freshness: "2026-12-09T08:00:00Z",
      series: [{ label: "أسبوع ١", value: 3000 }, { label: "bad", value: null }],
      warnings: [{ code: "cost_coverage_low" }, "small_n"],
    }, "ar");
    expect(m.value).toBe(12500.5);
    expect(m.n).toBe(214);
    expect(m.coverage).toBe(77);
    expect(m.comparison.deltaPct).toBe(8.25);
    expect(m.definition).toBe("الربح بعد التكلفة");
    expect(m.points).toHaveLength(1);
    expect(m.warnings.map((w) => w.code)).toEqual(["cost_coverage_low", "small_n"]);
  });

  it("never invents a value: missing stays null and insufficient", () => {
    const m = normalizeMetric({ id: "returns", status: "insufficient" });
    expect(m.value).toBeNull();
    expect(m.insufficient).not.toBeNull();
  });
});

describe("normalizeCardsResponse", () => {
  it("always returns the seven cards in order; absent ones are insufficient, not zero", () => {
    const { cards } = normalizeCardsResponse({
      cards: [{ id: "net_sales", value: 90000, unit: "currency", n: 300 }],
    });
    expect(cards.map((c) => c.metric.id)).toEqual([
      "net_sales", "gross_profit", "orders_aov", "sell_through",
      "returns", "channel_split", "size_colour_mover",
    ]);
    const profit = cards[1].metric;
    expect(profit.value).toBeNull();
    expect(profit.insufficient).not.toBeNull();
  });

  it("accepts a metrics object keyed by id", () => {
    const { cards } = normalizeCardsResponse({
      metrics: { returns: { value: 4.2, unit: "percent", n: 300 } },
    });
    expect(cards.find((c) => c.metric.id === "returns").metric.value).toBe(4.2);
  });
});
