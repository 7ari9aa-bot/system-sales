import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { snippetSummary } from "@/components/dashboard/GlobalSearch";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live15 cosmetic: snippet +N, SKU, badges, spaces, stale loading", () => {
  it("matched-only snippet shows two variants whole and counts the rest as +N", () => {
    const snippet = "SKU-1 · بيج · M، SKU-2 · بيج · L، SKU-3 · بيج · XL، SKU-4 · بيج · XXL";
    expect(snippetSummary(snippet)).toEqual({
      shown: ["SKU-1 · بيج · M", "SKU-2 · بيج · L"],
      extra: 2,
    });
    expect(snippetSummary("SKU-1 · بيج · M")).toEqual({ shown: ["SKU-1 · بيج · M"], extra: 0 });
    expect(snippetSummary("")).toEqual({ shown: [], extra: 0 });
    const search = read("../components/dashboard/GlobalSearch.jsx");
    expect(search).toContain("search.moreVariants");
    expect(search).not.toContain("block truncate text-[11.5px]");
  });

  it("SKU lines wrap whole instead of clipping, +N chip never shrinks", () => {
    const page = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).toContain("break-all font-mono");
    expect(page).not.toContain("block truncate font-medium");
    expect(page).toContain("shrink-0 whitespace-nowrap rounded-full bg-muted");
    const card = read("../cashier/components/inventory/ProductCard.jsx");
    expect(card).toContain("break-all");
  });

  it("matched-only badges never wrap mid-pill", () => {
    const page = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).toContain("shrink-0 whitespace-nowrap rounded-full bg-[#fff1e6]");
    expect(page).toContain("inline-block shrink-0 whitespace-nowrap rounded-full bg-[#fff1e6]");
    expect(read("../cashier/components/inventory/ProductCard.jsx")).toContain(
      "max-w-full whitespace-nowrap rounded-full bg-[#fff1e6]",
    );
    expect(read("../cashier/components/inventory/SizeMatrixTable.jsx")).toContain(
      "inline-block whitespace-nowrap rounded-full bg-[#fff1e6]",
    );
  });

  it("stale results carry a loading indicator while refetching", () => {
    const page = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).toContain("const refreshing = rows.length > 0");
    expect(page).toContain("catalog.refreshing");
    expect(page).toContain("aria-busy={refreshing || pagePending}");
    expect(read("../lib/i18n/ar.js")).toContain('"catalog.refreshing"');
    expect(read("../lib/i18n/en.js")).toContain('"catalog.refreshing"');
    expect(read("../lib/i18n/ar.js")).toContain('"search.matchedOnly"');
    expect(read("../lib/i18n/en.js")).toContain('"search.matchedOnly"');
  });
});
