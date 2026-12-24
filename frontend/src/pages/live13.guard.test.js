import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { toProductRow } from "@/cashier/lib/productRows";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live13 matched-variant scope", () => {
  it("«بيج» in the hoodie name does not vouch for grey variants", () => {
    const row = toProductRow(
      {
        id: "1",
        title: "هودي بيج شتوي",
        variants: [
          { sku: "H-B-M", stock: 3, option_values: { color: "بيج", size: "M" } },
          { sku: "H-B-L", stock: 2, option_values: { color: "بيج", size: "L" } },
          { sku: "H-G-M", stock: 9, option_values: { color: "رمادي", size: "M" } },
        ],
      },
      "بيج",
    );
    expect(row.matchedOnly).toBe(true);
    expect(row.variantCount).toBe(2);
    expect(row.totalVariantCount).toBe(3);
    expect(row.stockPieces).toBeUndefined(); // quantities live in purchases, never on the products page
  });

  it("name-only words still match every variant", () => {
    const row = toProductRow(
      { id: "1", title: "هودي بيج شتوي", variants: [
        { sku: "H-B-M", stock: 3, option_values: { color: "بيج" } },
        { sku: "H-G-M", stock: 9, option_values: { color: "رمادي" } },
      ] },
      "هودي",
    );
    expect(row.matchedOnly).toBe(false);
    expect(row.variantCount).toBe(2);
  });

  it("badge, URL search, matrix colour rows, dialog height", () => {
    const products = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(products).toContain("matchedOnlyBadge");
    expect(products).toContain('searchParams.get("q")');
    const inventory = read("../cashier/routes/_authed/inventory.index.jsx");
    expect(inventory).toContain('params.set("q", value.term)');
    const matrix = read("../cashier/components/inventory/SizeMatrixTable.jsx");
    expect(matrix).toContain("model+colour");
    const dialog = read("../cashier/components/inventory/ProductDetailsDialog.jsx");
    expect(dialog).toContain("max-h-[90dvh]");
    expect(dialog).not.toContain("products:write»");
    const global = read("../components/dashboard/GlobalSearch.jsx");
    expect(global).toContain("search.resultsCount");
  });
});
