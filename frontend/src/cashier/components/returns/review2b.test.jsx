import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ExchangeInvoiceSearch from "@/cashier/components/exchanges/ExchangeInvoiceSearch";
import ReturnTotalsBar from "./ReturnTotalsBar";

describe("review2-b returns/products fixes", () => {
  it("search with no matches is not a dead end: empty state source exists", () => {
    const src = readFileSync(new URL("../exchanges/ExchangeInvoiceSearch.jsx", import.meta.url), "utf8");
    expect(src).toContain("cashier.search.noMatches");
    expect(src).toContain("matches.length === 0");
    const h = renderToStaticMarkup(
      <ExchangeInvoiceSearch term="POS-999" onTermChange={() => {}} onSubmit={() => {}} error="" invoice={null} matches={[]} onPick={() => {}} onClear={() => {}} />,
    );
    expect(h).toContain("POS-999");
  });

  it("totals bar does not duplicate the settlement value", () => {
    const h = renderToStaticMarkup(<ReturnTotalsBar totals={{ pieces: 2, value: 270 }} />);
    expect(h).not.toContain("270");
    expect(h).toContain("عدد القطع المرتجعة");
  });

  it("Arabic returns strings are Arabic, not English", () => {
    const ar = readFileSync(new URL("../../../lib/i18n/ar.js", import.meta.url), "utf8");
    expect(ar).not.toContain('"cashier.returns.restockDefaultHint": "The default');
    expect(ar).not.toContain('"cashier.returns.log.noneYet": "No returns yet"');
    expect(ar).toContain("لا توجد مرتجعات بعد");
  });

  it("returns tables stack until 1800px so columns are not clipped in a half-width table", () => {
    // At 2xl (1536-1799) each half was ~600px: the items table scrolled sideways and the
    // product-name column was crushed to 0. Same breakpoint as exchanges.
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("min-[1800px]:grid-cols-2");
    expect(src).not.toContain("2xl:grid-cols-2");
  it("returns tables stack until 1800px so columns are not clipped at 1600", () => {
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("min-[1800px]:grid-cols-2");
    expect(src).not.toMatch(/(^|[^2])xl:grid-cols-2/);
  });

  it("product price keeps currency with the amount and filter selects have a positioned arrow", () => {
    const src = readFileSync(new URL("../products/ProductsCatalogPage.jsx", import.meta.url), "utf8");
    expect(src).toContain("whitespace-nowrap text-[15px]");
    expect(src).toContain("appearance-none pe-9");
    expect(src).toContain("bg-[position:left_0.75rem_center]");
  });
});
