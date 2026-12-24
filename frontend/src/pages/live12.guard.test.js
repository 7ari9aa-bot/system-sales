import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { toProductRow } from "@/cashier/lib/productRows";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const readBackend = (p) =>
  readFileSync(new URL(`../../../backend/${p}`, import.meta.url), "utf8");

describe("live12 search counts", () => {
  it("beige totals count beige variants only, not other colours", () => {
    const row = toProductRow(
      {
        id: "1",
        title: "قميص كتان أبيض",
        variants: [
          { sku: "A-BEIGE-M", stock: 3, price: 100, option_values: { color: "بيج", size: "M" } },
          { sku: "A-WHITE-M", stock: 7, price: 100, option_values: { color: "أبيض", size: "M" } },
        ],
      },
      "بيج",
    );
    expect(row.matchedOnly).toBe(true);
    expect(row.variantCount).toBe(1);
    expect(row.stockPieces).toBeUndefined(); // quantities live in purchases, never on the products page
    expect(row.skus).toEqual(["A-BEIGE-M"]);
  });

  it("inventory has one search box; matrix shows counter and clear", () => {
    const matrix = read("../cashier/components/inventory/SizeMatrixTable.jsx");
    expect(matrix).not.toContain("بحث باسم الموديل");
    expect(matrix).toContain("المعروض:");
    expect(matrix).toContain("مسح التصفية");
    expect(matrix).toContain("colorsList.join");
    const filters = read("../cashier/components/inventory/StockFilters.jsx");
    expect(filters).toContain("ابحث بالاسم أو اللون أو المقاس أو الكود");
    expect(filters).toContain('aria-label="مسح البحث"');
  });

  it("products SKU is labelled a variant code, never the slug", () => {
    const page = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).toContain("كود تركيبة:");
    expect(page).not.toContain("row.skus[0] ?? row.slug");
    expect(page).toContain("المطابق فقط: {n} من {total}");
  });

  it("global search separates type, explains match, offers edit", () => {
    const global = read("../components/dashboard/GlobalSearch.jsx");
    expect(global).toContain("تعديل المنتج");
    expect(global).toContain("rounded-full bg-muted");
    expect(readBackend("app/core/search.py")).toContain("AS snippet");
  });

  it("edit page has no duplicate total or internal phrases", () => {
    const form = read("../cashier/components/products/ProductForm.jsx");
    expect(form).not.toContain("products:write");
    expect(form).not.toContain("كود المنتج: {cur.createdProductId}");
    const pricing = read("../cashier/components/products/ProductPricingSection.jsx");
    expect(pricing).toContain("{!quantityReadOnly && (");
  });
});
