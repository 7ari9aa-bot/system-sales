import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ProductSummarySection from "./ProductSummarySection";

describe("ProductSummarySection: unknown stock is not a flashing zero", () => {
  it("a saved variant whose stock read failed reads as unknown, not 0 pieces", () => {
    const html = renderToStaticMarkup(
      <ProductSummarySection rows={[{ stock: null }, { stock: 40 }]} variantCount={2} />
    );
    expect(html).toContain("غير معروف الآن");
    expect(html).not.toContain("40");
    expect(html).toContain("إجمالي القطع");
  });

  it("before generation the summary says so instead of 0 combinations", () => {
    const html = renderToStaticMarkup(
      <ProductSummarySection rows={[{ stock: 0 }]} variantCount={0} />
    );
    expect(html).toContain("لسه ما اتولّدتش");
  });
});
