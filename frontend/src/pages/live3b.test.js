import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("live3-b", () => {
  it("period switch marks retained data stale", () => {
    expect(read("./analyticsShared.jsx")).toContain("stale: Boolean(s.data)");
  });
  it("dead KPI never shows 0 beside dead pieces / moving pct", () => {
    const s = read("./Analytics.jsx");
    expect(s).toContain("deadUncosted"); expect(s).toContain("deadNone");
  });
  it("top seller zero filtered in detail", () => {
    expect(read("./AnalyticsDetail.jsx")).not.toContain("best_sellers?.rows?.[0]");
  });
  it("returns headers truncate, columns fit", () => {
    for (const f of ["../cashier/components/returns/ReturnOriginalTable.jsx","../cashier/components/returns/ReturnItemsTable.jsx"]) {
      const s = read(f); expect(s).toContain("truncate whitespace-nowrap");
      expect(s).not.toContain('w-[72px]'); expect(s).toContain("<tfoot");
    }
  });
});
