import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const page = () => read("../../routes/_authed/returns.index.jsx");

// Restore (HAMED, 2026-12-23): «الجدولين جمب بعض مش تحت بعض». The
// returns tables sit side by side from 1024px like exchange, stacked
// below that — original first, items second. The old 1800px breakpoint
// stacked them on ordinary screens.
describe("returns two-table layout (restore 2026-12-23)", () => {
  it("side by side from 1024px, stacked below, never the old 1800px breakpoint", () => {
    const src = page();
    expect(src).toContain("returns-tables grid grid-cols-1");
    expect(src).toContain("lg:grid-cols-2");
    expect(src).not.toContain("1800px");
  });

  it("stacked order is original table first, return items second", () => {
    const src = page();
    expect(src.indexOf("<ReturnOriginalTable")).toBeGreaterThan(-1);
    expect(src.indexOf("<ReturnOriginalTable")).toBeLessThan(src.indexOf("<ReturnItemsTable"));
    expect(src.indexOf("<ReturnItemsTable")).toBeLessThan(src.indexOf("<ReturnSettlementBar"));
  });

  it("compact half-width columns are scoped to the returns page only", () => {
    const css = read("./returnsLayout.css");
    expect(css).toContain("@media (min-width: 1024px) and (max-width: 1799.98px)");
    expect(css).toContain(".returns-tables");
    expect(css).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(page()).toContain("returnsLayout.css");
  });
});
