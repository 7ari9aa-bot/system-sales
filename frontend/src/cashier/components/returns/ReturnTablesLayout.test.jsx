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
import { RETURNS_VISIBLE_ROWS } from "./returnTableLayout";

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

// The returns page shows both tables at the same size: a fixed 10-row viewport with the totals
// row pinned to the bottom, so extra rows scroll under it instead of pushing it away.
describe("return tables share one 10-row layout", () => {
  it("the original table shows exactly the shared row count when empty", () => {
    const h = wrap(<ReturnOriginalTable invoice={null} lines={[]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(rowCount(h)).toBe(RETURNS_VISIBLE_ROWS);
  });

  it("the items table shows exactly the shared row count when empty", () => {
    const h = wrap(<ReturnItemsTable lines={[]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(rowCount(h)).toBe(RETURNS_VISIBLE_ROWS);
  });

  it("both tables fill their column and scroll internally, no fixed height", () => {
    const original = wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    const items = wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    for (const h of [original, items]) {
      expect(h).toContain("min-h-0 flex-1");
      expect(h).toContain("overflow-auto scroll-slim");
      expect(h).not.toMatch(/height:\d+px/);
    }
  });

  it("both tables pin totals OUTSIDE the scroll area so row 10 never clips under it", () => {
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      // Footer after the scroll viewport, never a sticky overlay inside it:
      // a sticky footer clipped row 10 whenever the card height was not a
      // whole number of rows, and left a void above it when taller.
      expect(h.indexOf('data-testid="return-table-footer"')).toBeGreaterThan(h.indexOf("overflow-auto"));
      expect(section(h, "tfoot")).not.toContain("sticky");
      // <=10 rows: h-full table distributes card height across rows (no void).
      expect(h).toContain("h-full");
      expect(h).toContain("[scrollbar-gutter:stable]");
    }
  });

  it("rows beyond 10 scroll inside with bottom padding, not h-full", () => {
    const many = Array.from({ length: 12 }, (_, i) => ({ ...line, key: `v${i}` }));
    const h = wrap(<ReturnItemsTable lines={many} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(rowCount(h)).toBe(12);
    expect(h).toContain("pb-2");
    expect(h).toContain("[scroll-padding-bottom:0.5rem]");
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
    const cols = (h) => [...h.split('data-testid="return-table-footer"')[0].matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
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

  it("both tables fit their container with a flexible name column, never overflow", () => {
    // Every column carries a narrow container width and a wide one (@min-[860px]):
    // the narrow set must fit a 1024 till's ~646px table box with a readable name
    // remainder — no sideways scroll, no name column crushed to «اسم الم…» (finding 12).
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      expect(h).not.toMatch(/min-w-\[\d+px\]/);
      const cols = [...h.split('data-testid="return-table-footer"')[0].matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
      const narrow = cols.reduce((sum, c) => sum + Number(c.match(/w-\[(\d+)px\]/)?.[1] ?? 0), 0);
      // 646px is the table box on a 1024 till (sidebar + voice gutter + padding);
      // the narrow columns must leave the name column at least 72px there.
      expect(narrow).toBeLessThanOrEqual(646 - 72);
      // The wide set only applies from an 860px container, where it must also fit.
      const wide = cols.reduce((sum, c) => sum + Number(c.match(/@min-\[860px\]:w-\[(\d+)px\]/)?.[1] ?? c.match(/w-\[(\d+)px\]/)?.[1] ?? 0), 0);
      expect(wide).toBeLessThanOrEqual(860 - 72);
      expect(cols[2]).toBe("");
    }
  });

  it("shows exactly 10 numbered rows by default (density contract)", () => {
    expect(RETURNS_VISIBLE_ROWS).toBe(10);
  });

  it("gives the size column room and fits the container instead of overflowing", () => {
    for (const h of [
      wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />),
      wrap(<ReturnItemsTable lines={[line]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />),
    ]) {
      const cols = [...h.split('data-testid="return-table-footer"')[0].matchAll(/<col[\s/>][^>]*>/g)].map((m) => m[0].match(/class="([^"]*)"/)?.[1] ?? "");
      const widths = (c) => [...c.matchAll(/w-\[(\d+)px\]/g)].map((m) => Number(m[1]));
      expect(cols[2]).toBe(""); // اسم المنتج takes the flexible remainder
      // المقاس header fits at 11px in the wide set (live6-a screenshot), not «المقا…»;
      // the narrow set wraps it at 10px instead of truncating.
      expect(Math.max(...widths(cols[3]))).toBeGreaterThanOrEqual(52);
      expect(h).not.toMatch(/min-w-\[\d+px\]/); // fits container, never overflows
    }
  });

  it("filler rows are numbered slots carrying —, never fake lines", () => {
    // Density contract: exactly 10 numbered rows visible incl. empty; filler
    // slots carry "—" in every other cell so they cannot read as real items.
    const firstCells = (h) =>
      [...section(h, "tbody").matchAll(/<tr[^>]*>\s*<td[^>]*>([^<]*)<\/td>/g)].map((m) => m[1].trim());
    const emptyOriginal = wrap(<ReturnOriginalTable invoice={null} lines={[]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(firstCells(emptyOriginal)).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
    expect(emptyOriginal).toContain("—");
    const oneLine = wrap(<ReturnOriginalTable invoice={invoice} lines={[line]} totals={totals} onStart={() => {}} onQty={() => {}} onQtyStep={() => {}} onCancel={() => {}} onRestock={() => {}} />);
    expect(firstCells(oneLine)).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
    const emptyItems = wrap(<ReturnItemsTable lines={[]} totals={totals} onQty={() => {}} onQtyStep={() => {}} onRemove={() => {}} />);
    expect(firstCells(emptyItems)).toEqual(["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]);
  });
});

// The settlement box under the items table duplicated the value and carried the whole refund
// explanation as a paragraph, which made it far taller than the totals bar under the original
// table and clipped the bottom of the page. One value, one short line, details on demand.
describe("the settlement summary box is compact", () => {
  const bar = () => wrap(<ReturnSettlementBar value={270} restock onRestockChange={() => {}} reasons={[]} reason={null} onReasonChange={() => {}} lines={[]} takePayments={null} />);

  it("shows the return value once, not twice", () => {
    expect(bar().match(/270\.00/g).length).toBe(1);
  });

  it("keeps the refund explanation behind a collapsed note instead of a long paragraph", () => {
    const h = bar();
    expect(h).toContain("<details");
    expect(h).toContain("النقدي يخرج من درج الوردية");
    expect(h).not.toContain("max-w-[250px]");
  });
});

describe("the returns page fills the screen, tables side by side from 1024px", () => {
  it("page and shell carry the fixed work-surface geometry", () => {
    for (const page of ["returns.index.jsx", "exchanges.index.jsx"]) {
      const src = readFileSync(new URL(`../../routes/_authed/${page}`, import.meta.url), "utf8");
      expect(src).toContain("RETURNS_VISIBLE_ROWS");
      expect(src).toContain("min-[1024px]:grid-cols-2");
      expect(src).toContain("h-full min-h-0");
      expect(src).not.toContain("1800px");
    }
    const shell = readFileSync(new URL("../../../components/dashboard/DashboardLayout.jsx", import.meta.url), "utf8");
    expect(shell).toContain("(pos|purchases|returns|exchanges)");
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
