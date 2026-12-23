import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const pulse = read("../../apparel/dashboard/components/ApparelPulse.jsx");
const perf = read("../../apparel/dashboard/components/ApparelSalesPerformance.jsx");
const hook = read("../../hooks/useSalesStats.js");
const chart = read("./sections/SalesAreaChart.jsx");
const skeletons = read("../PageSkeletons.jsx");
const search = read("./GlobalSearch.jsx");

describe("live18-b dashboard guards", () => {
  it("net sales KPI opens the sales log, not the cashier POS", () => {
    expect(pulse).not.toContain('to="/cashier/pos"');
    expect(pulse).toContain('to="/cashier/sales"');
  });

  it("failed/absent KPI figures are an honest dash, not an eternal skeleton", () => {
    expect(pulse).toContain("overviewPending");
    expect(pulse).toContain('pending ? <DashSkeleton');
    expect(pulse).toContain(': "—"');
  });

  it("AOV is the server net_aov, visible on mobile, skeleton only while loading", () => {
    expect(hook).toContain("overview.net_aov");
    expect(perf).toContain("formatCurrency(live.netAov)");
    expect(perf).not.toContain("Math.round(netSales / orders)");
    expect(perf).not.toContain("hidden sm:block");
  });

  it("chart keeps negative net days: domain below zero, all-negative is not 'no sales'", () => {
    expect(chart).toContain("Math.min(0, dataMin)");
    expect(chart).not.toContain('domain={[0, "auto"]}');
    expect(perf).toContain("Number(d.revenue) === 0");
  });

  it("dashboard skeleton matches final geometry: title row, no phantom attention strip", () => {
    const dash = skeletons.slice(skeletons.indexOf("export function DashboardSkeleton"));
    expect(dash).toContain('h-7 w-72');
    expect(dash.slice(0, dash.indexOf("GenericSkeleton"))).not.toContain("h-9 w-9 shrink-0");
  });

  it("search keeps previous results while refreshing and clamps the active row", () => {
    expect(search).not.toContain("setHits(null);\n    setError");
    expect(search).toContain("active >= flat.length");
    expect(search).toContain("search.resultsCapped");
  });
});
