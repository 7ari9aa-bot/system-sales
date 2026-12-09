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
    expect(out.spec.formatValue(450)).toBe("450 ج.م");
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
    expect(out.spec.formatValue(12.34)).toBe("12.3%");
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
});
