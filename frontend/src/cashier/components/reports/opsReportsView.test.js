import { describe, expect, it } from "vitest";
import { stockAgeBuckets, stockAgeRows, stockAgeTotals } from "@/cashier/api/stockAgeReport";
import { reorderRows, reorderTotals } from "@/cashier/api/reorderReport";
import { profitRollups } from "@/cashier/api/profitReport";
import { bucketLabel, stockAgeCostWarning } from "./stockAgeView";
import { coverLabel, reorderColumns, reorderSummary, velocityLabel } from "./reorderView";
import { profitRollupColumns, rollupLabel } from "./profitView";
import ProfitRollupsSection from "./ProfitRollupsSection";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

describe("stock age shaping", () => {
  it("keeps an unknown cost null, never zero", () => {
    const [row] = stockAgeRows([
      { variant_id: "v1", model: "قميص", size: "M", colour: "أسود", units_on_hand: 3, days_on_shelf: 100, bucket: "91_180", cost_known: false, unit_cost: null, stock_value_at_cost: null },
    ]);
    expect(row.costKnown).toBe(false);
    expect(row.value).toBeNull();
    expect(row.daysOnShelf).toBe(100);
  });
  it("buckets carry their bounds and completeness", () => {
    const [b] = stockAgeBuckets([
      { bucket: "over_180", from_days: 181, to_days: null, variants: 2, units_on_hand: 13, stock_value_at_cost: "500.00", variants_without_cost: 1, cost_is_complete: false },
    ]);
    expect(b.toDays).toBeNull();
    expect(b.value).toBe(500);
    expect(bucketLabel(b)).toContain("180");
    expect(bucketLabel({ fromDays: 0, toDays: 30 })).toContain("30");
    expect(bucketLabel({ fromDays: 31, toDays: 60 })).toContain("31");
  });
  it("warns when the value is incomplete, silent only on the server's complete", () => {
    expect(stockAgeCostWarning(stockAgeTotals({ variants_without_cost: 2, cost_is_complete: false }))).toContain("2");
    expect(stockAgeCostWarning(stockAgeTotals({ variants_without_cost: 0, cost_is_complete: true }))).toBeNull();
    expect(stockAgeCostWarning(stockAgeTotals({}))).not.toBeNull();
  });
});

describe("reorder shaping and refusal", () => {
  it("a small sample keeps cover and velocity null and reads as a refusal", () => {
    const [row] = reorderRows([
      { variant_id: "v1", warehouse_id: "w1", model: "قميص", size: "S", units_on_hand: 1, reorder_level: 5, level_source: "variant", status: "low", deficit: 4, suggested_quantity: 4, net_units_sold_window: 2, velocity_per_day: null, days_of_cover: null, small_sample: true },
    ]);
    expect(row.daysOfCover).toBeNull();
    expect(row.velocityPerDay).toBeNull();
    expect(coverLabel(row)).toBe("عيّنة صغيرة");
    expect(velocityLabel(row)).toContain("مبيعات قليلة للحكم");
  });
  it("a judged row shows cover days and rate", () => {
    const [row] = reorderRows([
      { variant_id: "v1", warehouse_id: "w1", units_on_hand: 4, reorder_level: 5, status: "low", net_units_sold_window: 12, velocity_per_day: "0.43", days_of_cover: "9.3", small_sample: false },
    ]);
    expect(coverLabel(row)).toContain("9.3");
    expect(velocityLabel(row)).toContain("0.43");
  });
  it("summary names alerts, outs, window and quiet sizes", () => {
    const totals = reorderTotals({ alerts: 3, out_of_stock: 1, suggested_units: 9, quiet_variants: 2 });
    const text = reorderSummary(totals, 28);
    expect(text).toContain("3");
    expect(text).toContain("28");
    expect(text).toContain("2");
  });
});

describe("profit rollups shaping", () => {
  it("cuts keep money, margin, small sample and the unknown branch unnamed-by-us", () => {
    const rollups = profitRollups({
      by_product: [{ key: "p1", label: "قميص", units_sold: 11, units_returned: 0, revenue: "1100.00", cost: "550.00", gross_profit: "550.00", margin_pct: "50.00", units_without_cost: 0, small_sample: false }],
      by_size: [],
      by_colour: [],
      by_branch: [{ key: null, label: null, units_sold: 1, units_returned: 0, revenue: "100.00", cost: "0.00", gross_profit: "100.00", margin_pct: null, units_without_cost: 1, small_sample: true }],
      totals: { units_sold: 12, revenue: "1200.00", cost: "550.00", gross_profit: "650.00", margin_pct: "50.00", cost_is_complete: false },
    });
    expect(rollups.byProduct[0].profit).toBe(550);
    expect(rollups.byBranch[0].label).toBeNull();
    expect(rollups.byBranch[0].smallSample).toBe(true);
    expect(rollupLabel(rollups.byBranch[0], "branch")).toBe("فرع غير معروف");
    expect(rollupLabel({ label: "" }, "size")).toBe("من غير مقاس");
    const cols = profitRollupColumns("branch");
    expect(cols[0].text(rollups.byBranch[0])).toBe("فرع غير معروف");
    expect(cols[0].sub(rollups.byBranch[0])).toBe("عيّنة صغيرة");
  });
});

describe("the factory branch name in reports", () => {
  it("reads as the main branch in Arabic, never untranslated Main", () => {
    expect(rollupLabel({ label: "Main" }, "branch")).toBe("الفرع الرئيسي");
    expect(rollupLabel({ label: " main branch " }, "branch")).toBe("الفرع الرئيسي");
    const cols = profitRollupColumns("branch");
    expect(cols[0].text({ label: "Main" })).toBe("الفرع الرئيسي");
  });
  it("leaves a branch name the owner chose exactly as given", () => {
    expect(rollupLabel({ label: "فرع مدينة نصر" }, "branch")).toBe("فرع مدينة نصر");
    expect(rollupLabel({ label: "Main Street" }, "branch")).toBe("Main Street");
    expect(rollupLabel({ label: "Main" }, "product")).toBe("Main");
  });
  it("translates it in the reorder sub line too", () => {
    const variant = reorderColumns().find((c) => c.key === "variant");
    expect(variant.sub({ model: "جينز", colour: "أزرق", size: "32", branch: "Main" })).toBe("أزرق / 32 • الفرع الرئيسي");
  });
});

describe("profit rollup cuts", () => {
  const cut = (label) => ({
    id: label, label, unitsSold: 1, unitsReturned: 0, revenue: 100, cost: 50,
    profit: 50, margin: 50, unitsWithoutCost: 0, smallSample: false,
  });
  const totals = { unitsSold: 2, revenue: 200, cost: 100, profit: 100, margin: 50 };
  it("does not draw a one-row cut that only repeats the totals", () => {
    const html = renderToStaticMarkup(createElement(ProfitRollupsSection, {
      rollups: { byProduct: [cut("جينز")], bySize: [], byColour: [], byBranch: [cut("Main")], totals },
    }));
    expect(html).not.toContain("الربح حسب الفرع");
    expect(html).not.toContain("الربح حسب المنتج");
    expect(html).not.toContain("Main");
  });
  it("draws a cut once it compares two or more rows", () => {
    const html = renderToStaticMarkup(createElement(ProfitRollupsSection, {
      rollups: { byProduct: [], bySize: [], byColour: [], byBranch: [cut("Main"), cut("فرع تاني")], totals },
    }));
    expect(html).toContain("الربح حسب الفرع");
    expect(html).toContain("الفرع الرئيسي");
    expect(html).not.toContain(">Main<");
  });
});
