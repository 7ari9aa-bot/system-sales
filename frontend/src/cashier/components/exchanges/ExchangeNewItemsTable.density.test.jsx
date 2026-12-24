import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ExchangeNewItemsTable from "./ExchangeNewItemsTable";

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

  it("fills its column and scrolls internally like the returns tables", () => {
    const html = render();
    expect(html).toContain("min-h-0 flex-1");
    expect(html).toContain("overflow-auto scroll-slim");
    expect(html).not.toMatch(/height:\d+px/);
    expect(html).toContain("rounded-2xl");
    expect(html).toContain("shadow-card");
    // Totals footer outside the scroll viewport: row 10 never clips under it.
    expect(html.indexOf('data-testid="return-table-footer"')).toBeGreaterThan(html.indexOf("overflow-auto"));
    expect(html).toContain("h-full");
  });

  it("fixed-pixel columns with a flexible name column, headers never clipped", () => {
    const html = render();
    const cols = [...html.split('data-testid="return-table-footer"')[0].matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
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

  it("the page fills the screen, tables side by side from 1024px (HAMED)", () => {
    const src = readFileSync(new URL("../../routes/_authed/exchanges.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("RETURNS_VISIBLE_ROWS");
    expect(src).toContain("h-full min-h-0");
    expect(src).toContain("min-[1024px]:grid-cols-2");
    expect(src).not.toContain("1800px");
  });
});
