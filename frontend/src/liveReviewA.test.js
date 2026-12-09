// Live-review cluster A regression pins: settings title column clipping,
// dashboard voids / chart overlap, orders redirect.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { formatAxisValue } from "./components/dashboard/sections/SalesAreaChart.jsx";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

describe("live-review A", () => {
  it("orders links land on the sales log, not a new-sale POS screen", () => {
    const app = read("./App.jsx");
    expect(app).toContain('<Route path="/orders" element={<Navigate to="/cashier/sales" replace />} />');
    expect(app).toContain("`/cashier/sales/${rest}`");
    expect(app).not.toContain('path="/orders" element={<Navigate to="/cashier/pos"');
  });

  it("settings title column cannot be clipped by breadcrumb/control", () => {
    const css = read("./components/settings/redesign/redesign.css");
    expect(css).toMatch(/\.rs-search-item-breadcrumb \{[^}]*max-width: 38%/);
    expect(css).toMatch(/\.rs-row-label[^{]*\{[^}]*min-width: 0/);
    expect(css).toMatch(/\.rs-section-rail-head \{[^}]*overflow-wrap: anywhere/);
    expect(css).not.toMatch(/\.rs-row-value \{[^}]*white-space: nowrap/);
  });

  it("dashboard chart fills the stretched card (no bottom void)", () => {
    for (const rel of [
      "./apparel/dashboard/components/ApparelSalesPerformance.jsx",
      "./components/dashboard/sections/SalesPerformance.jsx",
    ]) {
      expect(read(rel)).toContain('"min-h-[200px] flex-1"');
    }
    expect(read("./components/dashboard/ui.jsx")).toContain("flex min-h-0 flex-1 flex-col px-4 pb-4");
  });

  it("chart axis labels stay compact and dots do not crowd the line", () => {
    expect(formatAxisValue(950)).toBe("950");
    expect(formatAxisValue(12500)).toBe("12.5k");
    expect(formatAxisValue(1250000)).toBe("1.3M");
    const chart = read("./components/dashboard/sections/SalesAreaChart.jsx");
    expect(chart).toContain("dot={false}");
    expect(chart).toContain("minTickGap={40}");
  });
});
