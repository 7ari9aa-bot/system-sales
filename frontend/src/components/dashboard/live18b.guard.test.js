import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const home = read("../../apparel/dashboard/homepage/Homepage.jsx");
const parts = read("../../apparel/dashboard/homepage/HomepageParts.jsx");
const hook = read("../../hooks/useSalesStats.js");
const chart = read("./sections/SalesAreaChart.jsx");
const skeletons = read("../PageSkeletons.jsx");
const search = read("./GlobalSearch.jsx");

describe("live18-b dashboard guards", () => {
  it("net sales drawer opens the sales log; the POS is only the new-sale action", () => {
    expect(home).toContain('sales: "/cashier/sales"');
    expect(home).toContain("home.command.hero.goSales");
    expect(home).toContain('pos: "/cashier/pos"');
  });

  it("homepage loading is a skeleton and failure is a retryable error, not an eternal skeleton", () => {
    expect(home).toContain("HomepageSkeleton");
    expect(home).toContain('data-testid="homepage-error"');
    expect(home).toContain("home.command.retry");
  });

  it("AOV is the server net_aov, visible on mobile, skeleton only while loading", () => {
    expect(hook).toContain("overview.net_aov");
    expect(home).toContain("money(today.aov)");
    expect(home).not.toContain("net / orders");
    expect(home).not.toContain("hidden sm:block");
  });

  it("chart keeps negative net days: domain below zero, all-negative is not 'no sales'", () => {
    expect(chart).toContain("Math.min(0, dataMin)");
    expect(chart).not.toContain('domain={[0, "auto"]}');
    expect(parts).toContain("Math.min(...values, 0)");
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
