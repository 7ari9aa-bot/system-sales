import { readFileSync } from "node:fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import ReturnItemsTable from "./ReturnItemsTable";
import ReturnOriginalTable from "./ReturnOriginalTable";
import ReturnSettlementBar from "./ReturnSettlementBar";
import ReturnTotalsBar from "./ReturnTotalsBar";
import ReturnHeaderBar from "./ReturnHeaderBar";
import { RETURNS_VISIBLE_ROWS, RETURN_TABLE_SCROLL_MAX_HEIGHT_PX } from "./returnTableLayout";

const line = { key: "v1", variantId: "v1", name: "قميص", barcode: "SKU-0001-0101", code: "SKU-0001-0101", qty: 2, maxQty: 2, returnQty: 1, unitNet: 270, total: 540, size: "", color: "", restock: null };
const wrap = (node) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
const totals = { pieces: 1, value: 270 };
const invoice = { detail: { order: { id: "o" }, lines: [] }, number: "POS-1" };
const section = (html, tag) => {
  const m = html.match(new RegExp(`<${tag}[\\s\\S]*?</${tag}>`));
  return m ? m[0] : "";
};
const rowCount = (html) => (section(html, "tbody").match(/<tr/g) || []).length;
// The footer cells cover every column: colSpan values plus one per plain cell.
const footerSpan = (html) => {
  const foot = section(html, "tfoot");
  const spans = [...foot.matchAll(/colspan="(\d+)"/gi)].map((m) => Number(m[1]));
  const cells = (foot.match(/<td/g) || []).length;
  return spans.reduce((s, v) => s + v, 0) + (cells - spans.length);
};

// The returns page shows both tables at the same size: a fixed 6-row viewport with the totals
// row pinned to the bottom, so extra rows scroll under it instead of pushing it away.
describe("return tables share one 6-row layout", () => {
  it("the original table shows exactly the shared row count when empty", () => {
    const h = wrap(<ReturnOriginalTable invoice={null} lines={[]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(rowCount(h)).toBe(RETURNS_VISIBLE_ROWS);
  });

  it("the items table shows exactly the shared row count when empty", () => {
    const h = wrap(<ReturnItemsTable lines={[]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(rowCount(h)).toBe(RETURNS_VISIBLE_ROWS);
  });

  it("both tables cap their scroll viewport at the same height", () => {
    const original = wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    const items = wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(RETURN_TABLE_SCROLL_MAX_HEIGHT_PX).toBe((RETURNS_VISIBLE_ROWS + 2) * 32);
    expect(original).toContain(`max-height:${RETURN_TABLE_SCROLL_MAX_HEIGHT_PX}px`);
    expect(items).toContain(`max-height:${RETURN_TABLE_SCROLL_MAX_HEIGHT_PX}px`);
  });

  it("both tables pin their totals row to the bottom of the scroll area", () => {
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      const foot = section(h, "tfoot");
      expect(foot).toContain("sticky");
      expect(foot).toContain("bottom-0");
    }
  });

  it("the items totals row covers all 10 columns, value under الإجمالي", () => {
    const h = wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(footerSpan(h)).toBe(10);
  });

  it("the original totals row covers all 9 columns", () => {
    const h = wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(footerSpan(h)).toBe(9);
  });

  it("both tables give their shared columns the same widths, so nothing is clipped differently", () => {
    const cols = (h) => [...h.matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
    const original = cols(wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />));
    const items = cols(wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />));
    expect(original.length).toBe(9);
    expect(items.length).toBe(10);
    // Shared columns, by position: index, code, name, size, colour, price, total.
    // (The quantity column differs by design — a stepper in the items table, a plain
    // figure in the original — and the items table has one extra column, the piece condition.)
    for (const [o, i] of [[0, 0], [1, 1], [2, 2], [3, 3], [4, 4], [6, 6], [7, 8]]) {
      expect(items[i]).toBe(original[o]);
    }
  });

  it("both tables keep a readable name column at their min-width", () => {
    // Fixed-pixel columns plus a table min-width: at any narrower container the
    // table scrolls sideways, so the name column is its full 180px instead of
    // the squeezed remainder that read «اسم الم…» (finding 12).
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      const minW = Number(h.match(/min-w-\[(\d+)px\]/)[1]);
      const cols = [...h.matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
      const fixed = cols.reduce((sum, c) => sum + Number(c.match(/w-\[(\d+)px\]/)?.[1] ?? 0), 0);
      expect(fixed).toBeLessThanOrEqual(minW);
      expect(cols[2]).toBe("w-[180px]");
    }
  });

  it("never scaffolds a huge empty grid: at most 6 filler rows (finding 12)", () => {
    expect(RETURNS_VISIBLE_ROWS).toBeLessThanOrEqual(6);
  });

  it("gives the name and size columns room and scrolls sideways instead of truncating headers", () => {
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      const cols = [...h.matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
      const px = (c) => Number(c.match(/w-\[(\d+)px\]/)?.[1] ?? 0);
      expect(px(cols[2])).toBeGreaterThanOrEqual(160); // اسم المنتج, not «اسم الم…»
      expect(px(cols[3])).toBeGreaterThanOrEqual(60); // المقاس, not «المقا…»
      expect(h).toMatch(/min-w-\[\d+px\]/); // narrow screens scroll, never squeeze
    }
  });

  it("filler rows keep the table's height but carry no number", () => {
    // Eleven numbered empty rows before any invoice loads read as eleven items. A filler
    // row is scaffolding, not a line: only real lines are numbered.
    const firstCells = (h) =>
      [...section(h, "tbody").matchAll(/<tr[^>]*>\s*<td[^>]*>([^<]*)<\/td>/g)].map((m) => m[1].trim());
    const emptyOriginal = wrap(<ReturnOriginalTable invoice={null} lines={[]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(firstCells(emptyOriginal)).toHaveLength(RETURNS_VISIBLE_ROWS);
    expect(firstCells(emptyOriginal).every((c) => c === "")).toBe(true);
    const oneLine = wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(firstCells(oneLine)[0]).toBe("1");
    expect(firstCells(oneLine).slice(1).every((c) => c === "")).toBe(true);
    const emptyItems = wrap(<ReturnItemsTable lines={[]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(firstCells(emptyItems).every((c) => c === "")).toBe(true);
  });
});

// The settlement box under the items table duplicated the value and carried the whole refund
// explanation as a paragraph, which made it far taller than the totals bar under the original
// table and clipped the bottom of the page. One value, one short line, details on demand.
describe("the settlement summary box is compact", () => {
  const bar = () => wrap(<ReturnSettlementBar value={270} restock onRestockChange={() => {}} reasons={[]} reason={null} onReasonChange={() => {}} lines={[]} takePayments={null} />);

  it("shows the return value once, not twice", () => {
    expect(bar().match(/270\.00 ج\.م/g).length).toBe(1);
  });

  it("keeps the refund explanation behind a collapsed note instead of a long paragraph", () => {
    const h = bar();
    expect(h).toContain("<details");
    expect(h).toContain("النقدي يخرج من درج الوردية");
    expect(h).not.toContain("max-w-[250px]");
  });
});

describe("the returns page uses the shared row layout, not a viewport fill", () => {
  it("the page passes the shared row count and no longer measures the viewport", () => {
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("RETURNS_VISIBLE_ROWS");
    expect(src).not.toContain("useFillRowCount");
  });

  it("the page carries the invoice's real customer name, never a hardcoded cash customer", () => {
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).not.toContain('customerName: "عميل نقدي"');
    expect(src).toContain("customer_name");
  });
});

// A bare space between Latin digits and Arabic text collapses visually in this RTL layout
// ("0قطعة", "06/12/202611:34"), even though the space is in the DOM. The number and the unit
// — and the date and the time — sit in separate elements with a real flex gap, so the gap
// cannot collapse.
describe("numbers and their units cannot run together", () => {
  it("the pieces count and its unit are separate elements", () => {
    const h = wrap(<ReturnTotalsBar totals={{ pieces: 0, value: 0 }} />);
    expect(h).toContain(">0</span>");
    expect(h).toContain(">قطعة</span>");
  });

  it("the header date and time are separate elements", () => {
    const h = renderToStaticMarkup(<MemoryRouter><ReturnHeaderBar employee="لونا" /></MemoryRouter>);
    expect(h).toMatch(/<\/span><span[^>]*>\d{1,2}:\d{2}/);
  });
});
