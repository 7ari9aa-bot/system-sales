import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * The cards above the grid must describe the shelf the grid is showing.
 *
 * They used to keep the previous answer on screen while the next one loaded (`placeholderData`), so
 * for a moment after switching branch the cards showed the old branch's — or the whole chain's —
 * totals under a grid that had already moved. A dash is honest; another shelf's number is not.
 */
const source = readFileSync(new URL("./useStock.js", import.meta.url), "utf8");

function hookBody(name) {
  const start = source.indexOf(`export function ${name}(`);
  expect(start, `${name} not found`).toBeGreaterThan(-1);
  const end = source.indexOf("\n}", start);
  return source.slice(start, end);
}

describe("useStockSummary reads one branch and never shows another branch's totals", () => {
  it("keys the query by the branch, so a switch is a different question", () => {
    expect(hookBody("useStockSummary")).toContain('"summary", warehouseId || "all"');
  });

  it("carries no placeholder, so the old branch's totals cannot be shown under the new grid", () => {
    expect(hookBody("useStockSummary")).not.toContain("placeholderData");
  });
});
