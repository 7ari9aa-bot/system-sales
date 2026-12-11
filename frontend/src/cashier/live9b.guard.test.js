import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live9-b products/log defects", () => {
  const products = read("./components/products/ProductsCatalogPage.jsx");
  it("loading never claims no-image before images settle", () => {
    expect(products).toContain("pending={products.isFetching}");
    expect(products.indexOf("!row.imageUrl && pending")).toBeLessThan(
      products.indexOf('t("catalog.imagePlaceholder"'),
    );
    expect(products).toContain('aria-label={t("catalog.loading"');
  });
  it("no orphan dash, +N explained, empty filters disabled, search hint + Enter", () => {
    expect(products).not.toContain('join(" · ") || "—"');
    expect(products).toContain("catalog.moreSkus");
    expect(products).toContain("disabled={!categories.data?.length}");
    expect(products).toContain("catalog.noCategories");
    expect(products).toContain("catalog.searchHint");
    expect(products).toContain('e.key === "Enter"');
  });
  it("exchange log export disabled when empty, search-empty message wins", () => {
    const log = read("./routes/_authed/exchanges.log.jsx");
    expect(log).toContain("disabled={rows.length === 0 || statsUnknown}");
    expect(log.indexOf("term || settlement ?")).toBeLessThan(log.indexOf("noneYet"));
  });
  it("voice circle gutter keeps summary cards uncovered", () => {
    expect(read("./components/ui-kit/LedgerStats.jsx")).toContain("pr-[76px]");
  });
});
