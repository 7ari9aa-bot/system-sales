import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ExchangeActionsBar from "./ExchangeActionsBar";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const page = () => read("../../routes/_authed/exchanges.index.jsx");

// Phase 3 (HAMED, 2026-12-23): the exchange tables sit side by side from
// 1024px, stacked below that — original first, replacement second — with
// the difference summary in the sticky actions bar so it is reachable in
// both layouts. Later the same day HAMED ordered returns side by side
// too; both pages share pairTableLayout.css compact half-width columns.
describe("exchange two-table layout (phase 3)", () => {
  it("side by side from 1024px, stacked below, never the old 1800px breakpoint", () => {
    const src = page();
    expect(src).toContain("lg:grid-cols-2");
    expect(src).toContain("grid-cols-1");
    expect(src).not.toContain("1800px");
  });

  it("stacked order is original table first, replacement second", () => {
    const src = page();
    expect(src.indexOf("<ReturnOriginalTable")).toBeGreaterThan(-1);
    expect(src.indexOf("<ReturnOriginalTable")).toBeLessThan(src.indexOf("<ExchangeNewItemsTable"));
    expect(src.indexOf("<ExchangeNewItemsTable")).toBeLessThan(src.indexOf("<ExchangeSettlementBar"));
  });

  it("compact half-width columns are scoped to the paired-table pages only", () => {
    const css = read("./pairTableLayout.css");
    expect(css).toContain("@media (min-width: 1024px) and (max-width: 1799.98px)");
    expect(css).toContain(".pair-tables");
    // No sideways scroll by construction: no table min-width forcing overflow.
    expect(css).not.toMatch(/table \{[^}]*min-width/);
    // Money/qty/action columns are never the ones that step aside.
    expect(css).not.toMatch(/col:nth-child\((8|9|10)\)[^}]*width: 0;/);
    // No literal colours: tokens only, so the design-guard ratchet shrinks.
    expect(css).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(page()).toContain("pairTableLayout.css");
    const returns = read("../../routes/_authed/returns.index.jsx");
    expect(returns).toContain("pair-tables grid grid-cols-1 items-start gap-3 lg:min-h-0 lg:flex-1 lg:grid-cols-2 lg:items-stretch");
    expect(returns).toContain("pairTableLayout.css");
    expect(returns).not.toContain("min-[1800px]:grid-cols-2");
  });

  it("bottom padding clears the sticky actions bar so cards scroll clear of it", () => {
    // Stacked below lg the page scrolls: bottom padding must exceed the
    // 54px bar + gap (4.5rem = 72px) or the totals/settlement cards
    // cannot scroll fully clear of the sticky bar. At lg the page is
    // exact viewport height with no page scroll, so no padding is owed.
    expect(page()).toContain("pb-[4.5rem]");
    expect(page()).toContain("lg:pb-0");
  });

  it("page fills the viewport at lg: no whole-page scroll, tables flex", () => {
    // HAMED 2026-12-23: "انا بتكلم علي سكرول الصفحة كلها" — the page
    // itself must not scroll at desktop; each table keeps its own
    // internal scroll, taller, with no dead space.
    for (const src of [page(), read("../../routes/_authed/returns.index.jsx")]) {
      expect(src).toContain("lg:h-full lg:min-h-0");
      expect(src).toContain("lg:min-h-0 lg:flex-1 lg:grid-cols-2 lg:items-stretch");
    }
    const css = read("./pairTableLayout.css");
    expect(css).toContain("@media (min-width: 1024px)");
    expect(css).toContain("height: auto !important");
    expect(css).toContain(".pair-tables table");
    // Per-table internal scroll stays: the viewport keeps overflow-auto
    // in the components; this sheet only makes it flexible.
    const shell = read("../../../components/dashboard/DashboardLayout.jsx");
    expect(shell).toContain("lg:h-dvh lg:max-h-dvh lg:min-h-0 lg:flex-none lg:overflow-hidden");
  });

  it("difference summary stays in the sticky actions bar (reachable stacked or side by side)", () => {
    const html = renderToStaticMarkup(
      <ExchangeActionsBar canComplete hasDraft busy={false} summary={{ back: 100, next: 130, diff: 30 }} onComplete={() => {}} onCancel={() => {}} />,
    );
    expect(html).toContain("sticky bottom-0");
    expect(html).toContain('role="status"');
  });

  it("complete button exposes its loading state and cannot be re-pressed while busy", () => {
    const html = renderToStaticMarkup(
      <ExchangeActionsBar canComplete hasDraft busy summary={{ back: 100, next: 100, diff: 0 }} onComplete={() => {}} onCancel={() => {}} />,
    );
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain("جارٍ التنفيذ…");
    expect(html).toMatch(/<button[^>]*disabled=""/);
    expect(html).toContain("animate-spin");
  });

  it("exchange buttons carry visible focus and active states", () => {
    for (const p of ["./ExchangeActionsBar.jsx", "./ExchangeNewItemsTable.jsx", "./ExchangeTender.jsx"]) {
      const src = read(p);
      expect(src, p).toContain("focus-visible:");
      expect(src, p).toContain("active:");
    }
  });
});
