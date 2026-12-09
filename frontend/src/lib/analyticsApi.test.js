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
      warnings: [{ code: "cost_coverage_low" }, "عدد الطلبات قليل، فالمتوسط تقريبي."],
    }, "ar");
    expect(m.value).toBe(12500.5);
    expect(m.n).toBe(214);
    expect(m.coverage).toBe(77);
    expect(m.comparison.deltaPct).toBe(8.25);
    expect(m.definition).toBe("الربح بعد التكلفة");
    expect(m.points).toHaveLength(1);
    expect(m.warnings.map((w) => w.code)).toEqual(["cost_coverage_low", "message"]);
    expect(m.warnings[1].message).toContain("تقريبي");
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
      // Real backend shape: `cards` is the envelope DICT, page cards are `items`.
      cards: { net_sales: { metric_id: "net_sales", value: "90000.00", n: 300 } },
      items: [{ id: "net_sales", value: "90000.00", unit: "currency", n: 300, status: "ok" }],
    });
    expect(cards.map((c) => c.metric.id)).toEqual([
      "net_sales", "gross_profit", "orders_aov", "sell_through",
      "returns", "channel_split", "size_colour_mover",
    ]);
    const profit = cards[1].metric;
    expect(profit.value).toBeNull();
    expect(profit.insufficient).not.toBeNull();
  });

  it("sparse shop (2 invoices, returns 110): every real number shows, none hidden", () => {
    // Mirrors the live Ybsbys43 payload shape: net 450, gross 560,
    // returns 110, 2 invoices — all 7 cards carried real values yet the
    // page showed «لسه مفيش بيانات كفاية» because it read `cards` (dict)
    // instead of `items`.
    const item = (id, value, unit, extra = {}) => ({
      id, value, unit, n: 2, coverage: null, definition: "تعريف",
      freshness: "2026-12-09T09:25:00Z", warnings: [], status: "ok",
      series: [], rows: [], ...extra,
    });
    const { cards } = normalizeCardsResponse({
      period: { since: "2026-11-09T00:00:00Z", until: "2026-12-09T00:00:00Z", days: 30 },
      freshness: "2026-12-09T09:25:00Z", currency: "EGP",
      cards: { net_sales: { metric_id: "net_sales", value: "450.00", n: 2 } },
      items: [
        item("net_sales", "450.00", "currency", {
          comparison: { delta_pct: null, delta_abs: "450.00", value: "0.00" },
          series: [{ label: "2026-12-08", value: "450.00" }],
        }),
        item("gross_profit", "180.00", "currency", {
          secondary_value: "32.1", secondary_unit: "percent", coverage: "100.0",
          rows: [{ label: "ملابس", value: "180.00" }],
        }),
        item("orders_aov", 2, "count", {
          secondary_value: "280.00", secondary_unit: "currency",
          warnings: ["عدد الطلبات قليل، فالمتوسط تقريبي."],
          series: [{ label: "2026-12-08", value: 2 }],
        }),
        item("sell_through", "4.0", "percent", {
          secondary_value: "0.00", secondary_unit: "currency",
          rows: [{ label: "هودي", value: "4.0" }],
        }),
        item("returns", "25.0", "percent", {
          secondary_value: "110.00", secondary_unit: "currency", points_unit: "count",
          warnings: ["القطع المباعة أقل من ٢٠، فالنسبة تقريبية."],
          rows: [{ label: "غير مسجل", value: 1 }],
        }),
        item("channel_split", "100.0", "percent", {
          rows: [{ label: "pos", value: "560.00", share: "100.0" }],
        }),
        item("size_colour_mover", 3, "count", { rows: [{ label: "M", value: 3 }] }),
      ],
    }, "ar");
    for (const { metric } of cards) {
      expect(metric.insufficient, metric.id).toBeNull();
      expect(metric.value, metric.id).not.toBeNull();
    }
    const byId = Object.fromEntries(cards.map((c) => [c.metric.id, c.metric]));
    expect(byId.net_sales.value).toBe(450);
    expect(byId.orders_aov.value).toBe(2);
    expect(byId.orders_aov.secondaryValue).toBe(280);
    expect(byId.returns.secondaryValue).toBe(110);
    expect(byId.returns.pointsUnit).toBe("count"); // reason rows are units, not %
    expect(byId.channel_split.points[0].label).toBe("المحل (الكاشير)");
  });
});

describe("basis + size/colour normalization", () => {
  it("keeps basis_label and basis code from the payload", () => {
    const m = normalizeMetric(
      { id: "returns", value: 50, unit: "percent", basis_label: "نسبة عدد القطع المرتجعة", rows: [] },
      "ar",
    );
    expect(m.basisLabel).toBe("نسبة عدد القطع المرتجعة");
    const coded = normalizeMetric({ id: "channel_split", value: 100, basis: "gross", rows: [] }, "ar");
    expect(coded.basis).toBe("gross");
    expect(coded.basisLabel).toBeNull();
  });

  it("colour rows render: separate size/colour fields compose one label", () => {
    const m = normalizeMetric(
      {
        id: "size_colour_mover", value: 3, unit: "count",
        rows: [
          { size: "M", colour: "أسود", value: 3 },
          { label: "L", color: "أبيض", value: 2 },
          { label: "XL · أحمر", colour: "أحمر", value: 1 },
        ],
      },
      "ar",
    );
    expect(m.points.map((p) => p.label)).toEqual(["M · أسود", "L · أبيض", "XL · أحمر"]);
  });

  it("backend colour_rows merge into size/colour card points", () => {
    const m = normalizeMetric(
      {
        id: "size_colour_mover", value: 3, unit: "count",
        rows: [{ label: "M", value: 3, on_hand: 10 }],
        size_rows: [{ label: "M", value: 3, on_hand: 10 }],
        colour_rows: [{ label: "أسود", value: 3, on_hand: 10 }],
      },
      "ar",
    );
    expect(m.points.map((p) => p.label)).toEqual(["M", "أسود"]);
  });
});

describe("redesign payload contract (FE fixture vs BE MetricEnvelopeOut)", () => {
  it("every fixture envelope carries the backend envelope fields", async () => {
    const { richPayload, sparsePayload } = await import("./analyticsFixture");
    const { normalizeAnalyticsResponse } = await import("./analyticsApi");
    const REQUIRED = ["metric_id", "name_ar", "definition_ar", "basis_ar", "unit",
      "status", "value", "n", "coverage", "period", "freshness", "warnings",
      "rows", "registry_version"];
    for (const payload of [richPayload(), sparsePayload()]) {
      for (const env of [...Object.values(payload.cards), ...Object.values(payload.previous)]) {
        for (const field of REQUIRED) expect(env).toHaveProperty(field);
      }
      const out = normalizeAnalyticsResponse(payload, "ar");
      expect(Object.keys(out.env).length).toBeGreaterThan(10);
      expect(out.insights.length).toBeGreaterThan(0);
      expect(out.comparison.code).toBe("previous_period");
    }
  });
});
