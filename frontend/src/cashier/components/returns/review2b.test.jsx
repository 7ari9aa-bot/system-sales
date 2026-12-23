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

  it("returns tables sit side by side from 1024px with compact half-width columns", () => {
    // HAMED 2026-12-23: returns side by side like exchange, not stacked until 1800px.
    // Half width at a 1024 till is ~316px/table, so pairTableLayout.css compacts columns
    // and steps reference columns aside by available width; the e2e table-columns spec
    // proves row number/total unclipped, no sideways scroll, name >= 64px.
    const src = readFileSync(new URL("../../routes/_authed/returns.index.jsx", import.meta.url), "utf8");
    expect(src).toContain("pair-tables grid grid-cols-1 items-start gap-3 lg:min-h-0 lg:flex-1 lg:grid-cols-2 lg:items-stretch");
    expect(src).toContain("pairTableLayout.css");
    expect(src).not.toContain("min-[1800px]:grid-cols-2");
    expect(src).not.toContain("2xl:grid-cols-2");
    // Bottom scroll room at least the sticky actions bar (h-9 buttons +
    // py-2 + border = 54px, ~102px when wrapped) plus a gap, so the
    // totals card and second table scroll fully clear of the bar.
    expect(src).toContain("pb-32");
  });

  it("product price keeps currency with the amount and filter selects have a positioned arrow", () => {
    const src = readFileSync(new URL("../products/ProductsCatalogPage.jsx", import.meta.url), "utf8");
    expect(src).toContain("whitespace-nowrap text-[15px]");
    // Phase 3: filter selects are DsSelect (native arrow kept, ds-input shell)
    expect(src).toContain("<DsSelect");
  });
});
