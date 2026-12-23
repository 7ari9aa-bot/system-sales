import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ExchangeNewItemsTable from "./ExchangeNewItemsTable";
import { RETURN_TABLE_HEIGHT_PX, RETURN_TABLE_SCROLL_HEIGHT_PX } from "../returns/returnTableLayout";

const render = () =>
  renderToStaticMarkup(
    <ExchangeNewItemsTable
      lines={[]}
      term=""
      onTermChange={() => {}}
      onSubmit={() => {}}
      onQty={() => {}}
      onQtyStep={() => {}}
      onRemove={() => {}}
      matches={[]}
      onPick={() => {}}
      totals={{ pieces: 0, value: 0 }}
      minRows={3}
    />,
  );

// Exchange tables are exactly like returns (HAMED): same fixed size and level, all 10
// rows visible, no column clipped by percentage widths.
describe("ExchangeNewItemsTable matches the returns table layout", () => {
  it("shows exactly 10 numbered rows when empty, ignoring a smaller fill count", () => {
    const html = render();
    const body = html.match(/<tbody>[\s\S]*?<\/tbody>/)[0];
    expect((body.match(/<tr/g) || []).length).toBe(10);
    expect(body).toContain("—");
  });

  it("is the same fixed height as the returns tables, never shrunk", () => {
    const html = render();
    expect(html).toContain(`height:${RETURN_TABLE_HEIGHT_PX}px`);
    expect(html).toContain(`height:${RETURN_TABLE_SCROLL_HEIGHT_PX}px`);
    expect(html).not.toContain("max-height");
    expect(html).toContain("rounded-2xl");
    expect(html).toContain("shadow-card");
  });

  it("fixed-pixel columns with a flexible name column, headers never clipped", () => {
    const html = render();
    const cols = [...html.matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
    expect(cols).toHaveLength(9);
    expect(cols[2]).toBe(""); // اسم المنتج takes the flexible remainder
    // Each column carries a narrow container width + a wide @min-[860px] width; the
    // wide set keeps the roomy headers, the narrow set fits a 1024 till with no
    // sideways scroll (headers wrap at 10px there instead of truncating).
    const widths = (c) => [...c.matchAll(/w-\[(\d+)px\]/g)].map((m) => Number(m[1]));
    const wide = (c) => Math.max(...widths(c), 0);
    const narrow = (c) => Math.min(...widths(c));
    expect(cols.every((c, i) => i === 2 || narrow(c) > 0)).toBe(true); // no percentage columns
    expect(wide(cols[1])).toBeGreaterThanOrEqual(64); // الباركود
    expect(wide(cols[3])).toBeGreaterThanOrEqual(52); // المقاس header fits at 11px (live6-a screenshot)
    expect(wide(cols[5])).toBeGreaterThanOrEqual(100); // الكمية stepper
    const narrowFixed = cols.reduce((sum, c, i) => sum + (i === 2 ? 0 : narrow(c)), 0);
    expect(narrowFixed).toBeLessThanOrEqual(646 - 72); // 1024 till table box, name >= 72px
  });

  it("the page uses the shared row layout inside a viewport fill (HAMED 2026-12-23)", () => {
    const src = readFileSync(new URL("../../routes/_authed/exchanges.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("RETURNS_VISIBLE_ROWS");
    expect(src).not.toContain("useFillRowCount");
    expect(src).toContain("lg:h-full lg:min-h-0 lg:overflow-hidden"); // whole page never scrolls at lg; tables scroll inside
    expect(src).not.toContain("grid-rows-[minmax(0,1fr)");
    expect(src).toContain("pair-tables grid grid-cols-1 items-start gap-3 lg:min-h-0 lg:flex-1 lg:grid-cols-2 lg:items-stretch"); // phase 3: side by side from 1024px
  });
});
