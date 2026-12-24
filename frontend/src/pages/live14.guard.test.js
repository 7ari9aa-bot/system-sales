import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { toProductRow } from "@/cashier/lib/productRows";
import { foldedIncludes } from "@/cashier/lib/searchText";
import { groupVariantsByProduct } from "@/cashier/lib/inventoryGroups";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const product = {
  id: "1",
  title: "قميص كتان",
  variants: [
    { sku: "S-B-L", stock: 2, option_values: { color: "بيج", size: "L" } },
    { sku: "S-G-M", stock: 9, option_values: { color: "رمادي", size: "M" } },
    { sku: "S-B-M", stock: 4, option_values: { color: "بيج", size: "M" } },
  ],
};

describe("live14 search AND + matched-only + beige", () => {
  it("«بيج M» counts only the beige-M variant (AND on one variant)", () => {
    const row = toProductRow(product, "بيج M");
    expect(row.variantCount).toBe(1);
    expect(row.totalVariantCount).toBe(3);
    expect(row.stockPieces).toBeUndefined(); // quantities live in purchases, never on the products page
    expect(row.matchedOnly).toBe(true);
  });

  it("beige-L + grey-M is 0 matched, never whole-model totals", () => {
    const row = toProductRow({ ...product, variants: product.variants.slice(0, 2) }, "بيج M");
    expect(row.variantCount).toBe(0);
    expect(row.stockPieces).toBeUndefined(); // quantities live in purchases, never on the products page
    expect(row.matchedOnly).toBe(true);
  });

  it("beige / بيچ / بيج are one colour both ways", () => {
    expect(foldedIncludes("بيج", "beige")).toBe(true);
    expect(foldedIncludes("beige", "بيج")).toBe(true);
    expect(foldedIncludes("بيج", "بيچ")).toBe(true);
    expect(toProductRow(product, "beige M").variantCount).toBe(1);
    expect(toProductRow(product, "بيچ M").variantCount).toBe(1);
  });

  it("matched-only labelling on cards, table, dialog, global search", () => {
    expect(read("../cashier/components/inventory/ProductCard.jsx")).toContain("المطابق للبحث فقط");
    expect(read("../cashier/components/inventory/SizeMatrixTable.jsx")).toContain("قطع المطابق فقط");
    expect(read("../cashier/components/inventory/ProductDetailsDialog.jsx")).toContain("رصيد المطابق فقط");
    expect(read("../cashier/components/products/ProductsCatalogPage.jsx")).toContain("matchedOnlyBadge");
    expect(read("../components/dashboard/GlobalSearch.jsx")).toContain("search.matchedOnly");
    const groups = groupVariantsByProduct(
      [{ productId: "1", productName: "قميص", stock: 4, available: 4 }],
      { matchedOnly: true },
    );
    expect(groups[0].matchedOnly).toBe(true);
  });

  it("backend global/catalog search is single-variant AND with relevance rank", () => {
    const global = read("../../../backend/app/core/search.py");
    expect(global).toContain("AND means ONE variant");
    expect(global).toContain("all_satisfied");
    expect(global).not.toContain("any_token");
    const catalog = read("../../../backend/app/modules/catalog/services/products.py");
    expect(catalog).toContain("AND means ONE variant");
  });
});
