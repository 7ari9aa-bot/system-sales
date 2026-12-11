import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live8 defects", () => {
  it("invoice search aborts superseded requests, never retries, shows searching", () => {
    expect(read("./api/usePosSale.js")).toContain("retry: false");
    expect(read("./api/posApi.js")).toContain("searchReceipts: (q, limit = 20, signal)");
    const search = read("./components/exchanges/ExchangeInvoiceSearch.jsx");
    expect(search).toContain("جارٍ البحث عن الفاتورة");
    expect(search.indexOf("searching && matches.length === 0")).toBeLessThan(
      search.indexOf("لا توجد فاتورة مطابقة"),
    );
  });
  it("exchange log has no filler rows when empty", () => {
    expect(read("./routes/_authed/exchanges.log.jsx")).not.toContain("minRows={10}");
  });
  it("item name/SKU wrap and colour name shows in both exchange tables", () => {
    for (const p of ["./components/returns/ReturnOriginalTable.jsx", "./components/exchanges/ExchangeNewItemsTable.jsx"]) {
      const src = read(p);
      expect(src).not.toContain("showLabel={false}");
      expect(src).toContain("break-words");
      expect(src).toContain("break-all");
    }
  });
  it("summary rides the sticky actions bar", () => {
    expect(read("./components/exchanges/ExchangeActionsBar.jsx")).toContain("sticky bottom-0");
    expect(read("./components/exchanges/ExchangeActionsBar.jsx")).toContain("summary.diff");
  });
  it("products first cards and hero load eagerly, hero placeholder is not dark", () => {
    expect(read("./components/products/ProductsCatalogPage.jsx")).toContain("priority={index < 10}");
    const hero = read("./components/ui-kit/PageHero.jsx");
    expect(hero).toContain('loading="eager"');
    expect(hero).not.toContain("bg-[#33322E]");
  });
});
