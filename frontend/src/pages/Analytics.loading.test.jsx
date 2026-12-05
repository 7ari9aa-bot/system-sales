// @vitest-environment node
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/hooks/useSalesStats", () => ({
  default: vi.fn(),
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
