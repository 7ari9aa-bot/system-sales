import { describe, expect, it } from "vitest";
import { chartBlocksOf, chartSpecOf, isChartBlock } from "./chartBlock";

describe("chart block contract", () => {
  it("reads the canonical shape, Decimal-string values included", () => {
    const out = chartSpecOf({
      type: "chart",
      chart_type: "line",
      title: "صافي المبيعات",
      subtitle: "آخر ٣٠ يوم",
      unit: "currency",
      points: [
        { label: "السبت", value: "450.00" },
        { label: "الأحد", value: 300 },
      ],
      n: 12,
      coverage: 0.9,
      warnings: ["عينة صغيرة"],
    });
    expect(out.spec.type).toBe("line");
    expect(out.spec.points).toEqual([
      { label: "السبت", value: 450 },
      { label: "الأحد", value: 300 },
    ]);
    expect(out.spec.formatValue(450)).toBe("\u2066450\u00A0\u2067ج.م\u2069\u2069");
    expect(out.n).toBe(12);
    expect(out.coverage).toBe(0.9);
    expect(out.warnings).toEqual(["عينة صغيرة"]);
  });

  it("tolerates the documented aliases (rows/name/kind, nested chart)", () => {
    const bar = chartSpecOf({
      type: "metric_chart",
      kind: "bar",
      name_ar: "أفضل المنتجات",
      unit: "count",
      rows: [{ name: "هودي", value: "7" }],
    });
    expect(bar.spec).toMatchObject({ type: "bar", title: "أفضل المنتجات" });
    expect(bar.spec.points[0]).toEqual({ label: "هودي", value: 7 });

    const donut = chartSpecOf({
      type: "chart",
      title: "القنوات",
      unit: "currency",
      chart: { type: "donut", points: [{ label: "المحل", value: 60, share: 60 }] },
    });
    expect(donut.spec.type).toBe("donut");
    expect(donut.spec.points[0].share).toBe(60);
  });

  it("percent values format with %, unknown chart type falls back to line", () => {
    const out = chartSpecOf({
      type: "chart",
      chart_type: "scatter",
      title: "المرتجعات",
      unit: "percent",
      points: [{ label: "أسبوع", value: 12.34 }],
    });
    expect(out.spec.type).toBe("line");
    expect(out.spec.formatValue(12.34)).toBe("\u206612.3%\u2069");
  });

  it("empty points with a title still renders (honest empty state)", () => {
    const out = chartSpecOf({ type: "chart", chart_type: "bar", title: "المبيعات", points: [] });
    expect(out.spec.points).toEqual([]);
  });

  it("non-chart and content-free blocks render nothing", () => {
    expect(isChartBlock({ type: "kpi" })).toBe(false);
    expect(chartSpecOf({ type: "kpi", value: "5" })).toBeNull();
    expect(chartSpecOf({ type: "chart", points: [] })).toBeNull();
    expect(chartSpecOf(null)).toBeNull();
    expect(chartBlocksOf([{ type: "kpi" }, { type: "chart" }, null])).toHaveLength(1);
    expect(chartBlocksOf(undefined)).toEqual([]);
  });

  it("drops points without a numeric value instead of drawing them as zero", () => {
    const out = chartSpecOf({
      type: "chart",
      title: "x",
      points: [
        { label: "a", value: null },
        { label: "b", value: "oops" },
        { label: "c", value: 5 },
      ],
    });
    expect(out.spec.points).toEqual([{ label: "c", value: 5 }]);
  });

  it("money points under a percent headline read EGP, never % (live 450%)", () => {
    const out = chartSpecOf({
      type: "chart", chart_type: "bar", title: "المقارنة بالفترة اللي فاتت",
      headline: null, headline_unit: "percent", headline_label_ar: "المقارنة بالفترة اللي فاتت",
      unit: "currency",
      points: [
        { label: "الفترة دي", value: "450.00", share: null },
        { label: "الفترة اللي قبلها", value: "0.00", share: null },
      ],
      n: 2,
    });
    expect(out.spec.formatValue(450)).toBe("\u2066450\u00A0\u2067ج.م\u2069\u2069");
    expect(out.spec.formatValue(0)).toBe("\u20660\u00A0\u2067ج.م\u2069\u2069");
    expect(out.headline).toBeNull();
  });

  it("a differing-unit headline shows labelled in its own unit", () => {
    const out = chartSpecOf({
      type: "chart", chart_type: "bar", title: "نسبة المرتجعات",
      headline: "19.6", headline_unit: "percent", headline_label_ar: "نسبة المرتجعات",
      unit: "count", unit_label_ar: "قطعة",
      points: [
        { label: "مقاس", value: "2", share: "66.7" },
        { label: "لون", value: "1", share: "33.3" },
      ],
    });
    expect(out.spec.formatValue(2)).toBe("\u20662\u00A0\u2067قطعة\u2069\u2069");
    expect(out.spec.points[0].share).toBe(66.7);
    expect(out.headline).toEqual({ label: "نسبة المرتجعات", text: "\u206619.6%\u2069" });
  });

  it("weeks points say weeks; percent points say %", () => {
    const weeks = chartSpecOf({
      type: "chart", chart_type: "bar", title: "المخزون يكفي كام أسبوع",
      unit: "weeks", unit_label_ar: "أسبوع",
      points: [{ label: "هودي", value: "4.0" }, { label: "بنطلون", value: "12.0" }],
    });
    expect(weeks.spec.formatValue(4)).toBe("\u20664\u00A0\u2067أسبوع\u2069\u2069");
    const pct = chartSpecOf({
      type: "chart", chart_type: "bar", title: "هامش الربح", unit: "percent",
      points: [{ label: "هودي", value: "40.0" }, { label: "بنطلون", value: "10.0" }],
    });
    expect(pct.spec.formatValue(40)).toBe("\u206640%\u2069");
  });
});
