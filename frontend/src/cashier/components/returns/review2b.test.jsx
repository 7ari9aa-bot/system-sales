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

  it("returns tables sit side by side from 1024px (HAMED 2026-12-23)", () => {
    // Restore: the 1800px breakpoint stacked the tables on ordinary
    // screens. Half-width columns compact in returnsLayout.css instead
    // of crushing the product-name column. Same breakpoint as exchange.
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("lg:grid-cols-2");
    expect(src).not.toContain("1800px");
  });

  it("product price keeps currency with the amount and filter selects have a positioned arrow", () => {
    const src = readFileSync(new URL("../products/ProductsCatalogPage.jsx", import.meta.url), "utf8");
    expect(src).toContain("whitespace-nowrap text-[15px]");
    // Phase 3: filter selects are DsSelect (native arrow kept, ds-input shell)
    expect(src).toContain("<DsSelect");
  });
});
