// @vitest-environment node
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/hooks/useSalesStats", () => ({
  default: vi.fn(),
  // Mirrors the pure helper in useSalesStats.js (cashier's measured refund
  // rate, added to Analytics.jsx by the cashier merge). The page calls it
  // unconditionally, so the mock must provide it or every render throws.
  refundRatePct: (gross, refunded) => {
    const g = Number(gross);
    const r = Number(refunded);
    if (!Number.isFinite(g) || !Number.isFinite(r) || g <= 0) return null;
    return Math.round((r / g) * 1000) / 10;
  },
}));

// Server rendering has no browser. Stub only what these pages read while rendering, so the test
// needs no DOM library; anything ELSE undefined still throws, which is the point.
const store = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), clear: () => m.clear() };
};
{
  vi.stubGlobal("localStorage", store());
  vi.stubGlobal("sessionStorage", store());
  vi.stubGlobal("window", {
    location: { href: "http://t/x", search: "", pathname: "/x", origin: "http://t", hash: "" },
    localStorage,
    sessionStorage,
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
  });
  vi.stubGlobal("document", { documentElement: { lang: "en", dir: "ltr", classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {} }, cookie: "", title: "" });
  vi.stubGlobal("navigator", { language: "en", languages: ["en"] });
}

const { I18nProvider } = await import("@/lib/i18n");
const useSalesStats = (await import("@/hooks/useSalesStats")).default;
const { default: Analytics } = await import("./Analytics");

function renderPage() {
  return renderToString(
    <I18nProvider>
      <MemoryRouter>
        <Analytics />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("Analytics loading states", () => {
  it("shows — instead of 0 while the stats are still loading", () => {
    vi.mocked(useSalesStats).mockReturnValue(null);
    const html = renderPage();
    // Four metric-strip values (net sales, orders, AOV, estimated profit) plus the LTV card:
    // every one renders an em-dash while `live` is null, never a 0.
    expect(html.match(/—/g)?.length ?? 0).toBeGreaterThanOrEqual(4);
    expect(html).toContain("Loading…");
  });

  it("shows — instead of 0 while the dashboard resolved but the overview is still loading", () => {
    // The real hook returns a truthy object as soon as the dashboard resolves,
    // with netSales: null until the overview lands — gating on `live` alone
    // flashed "EGP 0" for the whole overview load (worse with a cached
    // dashboard, which resolves instantly).
    vi.mocked(useSalesStats).mockReturnValue({
      netSales: null,
      orders: null,
      trend: [],
      sources: null,
      overviewLoading: true,
      overviewError: "",
      dashboardError: "",
      retryDashboard: () => {},
      retryOverview: () => {},
    });
    const html = renderPage();
    expect(html.match(/—/g)?.length ?? 0).toBeGreaterThanOrEqual(4);
    expect(html).toContain("Loading…");
    // No fabricated figures leak into the loading state either.
    expect(html).not.toContain("Return rate: 2.1%");
    expect(html).not.toContain("Stable last 30 days");
  });

  it("shows the error with Retry instead of fake 0s when the dashboard fails", () => {
    vi.mocked(useSalesStats).mockReturnValue({
      dashboardError: "Could not load dashboard data",
      overviewError: "",
      retryDashboard: () => {},
      retryOverview: () => {},
    });
    const html = renderPage();
    expect(html).toContain("Could not load dashboard data");
    expect(html).toContain("Retry");
    expect(html.match(/—/g)?.length ?? 0).toBeGreaterThanOrEqual(4);
    expect(html).not.toContain("Return rate: 2.1%");
    expect(html).not.toContain("Stable last 30 days");
  });

  it("shows the real figures once the stats arrive", () => {
    vi.mocked(useSalesStats).mockReturnValue({
      netSales: 123456.78,
      orders: 42,
      trend: [],
      sources: null,
      dashboardError: null,
      overviewError: null,
      retryDashboard: () => {},
      retryOverview: () => {},
    });
    const html = renderPage();
    expect(html).toContain("123,456.78");
    expect(html).not.toContain("Loading…");
  });
});

// The low-stock card used to be hard-coded text ("Items approaching reorder
// level") rendered on every visit, while the inventory page — reading the
// same StockViewService.summary aggregate behind GET /analytics/dashboard —
// said 0 low / 0 out (UX pass round 2: 101 pieces in stock, "0 صنفاً نفد
// تماماً • 0 صنفاً منخفضاً"). The card must be driven by live.lowStock /
// live.outOfStock, the same counts the dashboard's NeedsAttention section
// already uses: no shortage claim while the counts are unknown, an all-clear
// when both bands are zero, and the alert with real counts only when
// something is actually low or out.
describe("the low-stock card", () => {
  const loaded = (overrides) => ({
    netSales: 0,
    orders: 1,
    trend: [],
    sources: null,
    grossRevenue: 450,
    refundedAmount: 450,
    dashboardError: null,
    overviewError: null,
    retryDashboard: () => {},
    retryOverview: () => {},
    ...overrides,
  });

  it("does not claim shortages when nothing is low or out of stock", () => {
    vi.mocked(useSalesStats).mockReturnValue(loaded({ lowStock: 0, outOfStock: 0 }));
    const html = renderPage();
    expect(html).not.toContain("approaching reorder level");
    expect(html).not.toContain("out of stock");
    expect(html).toContain("No low or out-of-stock items");
  });

  it("claims shortages with real counts when items are low or out", () => {
    vi.mocked(useSalesStats).mockReturnValue(loaded({ lowStock: 2, outOfStock: 1 }));
    const html = renderPage();
    expect(html).toContain("2 approaching reorder level");
    expect(html).toContain("1 out of stock");
  });

  it("claims nothing while the stock counts are still unknown", () => {
    vi.mocked(useSalesStats).mockReturnValue(null);
    const html = renderPage();
    expect(html).not.toContain("approaching reorder level");
    expect(html).not.toContain("out of stock");
    expect(html).not.toContain("No low or out-of-stock items");
    expect(html).toContain("Loading stock status");
  });
});
