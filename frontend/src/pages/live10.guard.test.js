import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { searchCatalog } from "@/cashier/api/catalogAdapter";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live10 search/exchange/inventory defects", () => {
  it("alternative search: name+colour tokens match, placeholder says colour", () => {
    const catalog = [
      { id: "v1", productName: "قميص كلاسيك", sku: "SH-1", barcode: "", color: "أحمر", size: "L" },
      { id: "v2", productName: "قميص كلاسيك", sku: "SH-2", barcode: "", color: "أزرق", size: "M" },
    ];
    expect(searchCatalog(catalog, "أحمر").map((v) => v.id)).toEqual(["v1"]);
    expect(searchCatalog(catalog, "قميص احمر").map((v) => v.id)).toEqual(["v1"]);
    expect(searchCatalog(catalog, "قميص أخضر")).toEqual([]);
    const table = read("../cashier/components/exchanges/ExchangeNewItemsTable.jsx");
    expect(table).toContain('placeholder="الاسم أو اللون أو الباركود"');
  });

  it("exchange/returns SKU column: 120px in a wide container, 68px narrow, full code in title", () => {
    for (const p of [
      "../cashier/components/exchanges/ExchangeNewItemsTable.jsx",
      "../cashier/components/returns/ReturnOriginalTable.jsx",
      "../cashier/components/returns/ReturnItemsTable.jsx",
    ]) {
      const src = read(p);
      // Container widths: 120px from an 860px container (wide enough not to
      // wrap-clip in the fixed row), 68px below it so the table fits a 1024
      // till / half of the 1800px layout without a sideways scroll.
      expect(src).toContain('<col className="w-[68px] @min-[860px]:w-[120px]" />');
      expect(src).toContain("title={line.barcode}");
    }
  });

  it("products: placeholder promises colour/size, clear returns to the default status", () => {
    const src = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(src).toContain("ابحث بالاسم أو اللون أو المقاس أو الكود");
    expect(src).toContain("const DEFAULT_FILTERS");
    expect(src).toContain("setFilters(DEFAULT_FILTERS)");
    expect(src).not.toContain('patch({ term: "", categoryId: "", brandId: "", season: "", status: "" })');
    expect(src).toContain("اعرض كل الحالات");
  });

  it("inventory: search placeholder not under the icon, plurals agree with the count", () => {
    const filters = read("../cashier/components/inventory/StockFilters.jsx");
    expect(filters).toContain('placeholder="ابحث بالاسم أو اللون أو المقاس أو الكود"');
    expect(filters).toContain("ps-10");
    expect(filters).not.toContain("pe-10");
    for (const p of [
      "../cashier/routes/_authed/inventory.index.jsx",
      "../cashier/components/inventory/InventoryProductGrid.jsx",
      "../cashier/components/inventory/StocktakeTable.jsx",
      "../cashier/routes/_authed/inventory.movements.jsx",
    ]) {
      const src = read(p);
      expect(src).toContain("arabicCount(");
      expect(src).not.toMatch(/\} صنفاً|\} منتجًا|\} متغيرًا|\} حركة •/);
    }
  });
});
