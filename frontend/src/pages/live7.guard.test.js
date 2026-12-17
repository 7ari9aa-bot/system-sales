import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const read = (p) => readFileSync(join(process.cwd(), p), "utf8");

describe("live7 defects", () => {
  it("exchange/returns index column fits row 10 and footer label is padded, table never squeezes", () => {
    for (const p of [
      "src/cashier/components/exchanges/ExchangeNewItemsTable.jsx",
      "src/cashier/components/returns/ReturnOriginalTable.jsx",
      "src/cashier/components/returns/ReturnItemsTable.jsx",
    ]) {
      const s = read(p);
      // Index/total container widths: 36/108px narrow, 46/118px from an 860px
      // container — the wide pair fits fallback fonts (DejaVu in CI) without
      // clipping row 10 or the footer total.
      expect(s).toContain('<col className="w-[36px] @min-[860px]:w-[46px]" />');
      expect(s).toContain('<col className="w-[108px] @min-[860px]:w-[118px]" />');
      expect(s).not.toContain('w-[28px]');
      expect(s).toContain("HCELL");
      // Never squeezes: no table min-width forcing sideways scroll, the name
      // column stays flexible, and the fixed columns leave it >= 72px both in
      // the narrow 646px till box and at the 860px wide breakpoint.
      expect(s).not.toMatch(/min-w-\[\d+px\]/);
      const cols = [...s.matchAll(/<col(?: className="([^"]*)")? \/>/g)].map((m) => m[1] ?? "");
      expect(cols.filter((c) => c === "")).toHaveLength(1);
      const narrow = cols.reduce((sum, c) => sum + Number(c.match(/(?<!:)w-\[(\d+)px\]/)?.[1] ?? 0), 0);
      const wide = cols.reduce(
        (sum, c) => sum + Number(c.match(/@min-\[860px\]:w-\[(\d+)px\]/)?.[1] ?? c.match(/w-\[(\d+)px\]/)?.[1] ?? 0),
        0,
      );
      expect(narrow).toBeLessThanOrEqual(646 - 72);
      expect(wide).toBeLessThanOrEqual(860 - 72);
    }
  });

  it("exchange log search promises only columns shown (customer column exists)", () => {
    expect(read("src/cashier/components/exchanges/exchangeLogColumns.jsx")).toContain('header: "العميل"');
    expect(read("src/cashier/components/exchanges/ExchangeLogFilters.jsx")).toContain("أو العميل أو الصنف");
  });

  it("product card image cannot strand on placeholder after cached load", () => {
    const s = read("src/cashier/components/products/ProductsCatalogPage.jsx");
    expect(s).not.toContain('useEffect(() => { setState(row.imageUrl');
    expect(s).toContain("el?.complete && el.naturalWidth > 0");
    expect(s).toContain("key={row.imageUrl");
  });
});
