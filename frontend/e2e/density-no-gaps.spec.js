import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { mockCashierDay } from "./support/cashierDay.js";

// HAMED cards contract (2026-12-10): separated cards with comfortable
// spacing (the 2-3px no-gaps rule is abandoned — content merged together).
// The 10 numbered rows are the drawn tables' contract (returns/exchange)
// only — the sales log, customers, shifts and inventory tables render their
// real rows (an empty shop renders an empty state, zero body rows), so
// asserting 10 rows on every table was asserting a contract those pages
// never had, and only passed while the 600ms snapshot beat their render.
const ROUTES = [
  "/dashboard",
  "/customers",
  "/cashier/sales",
  "/cashier/shifts",
  "/cashier/products",
  "/cashier/inventory",
  "/cashier/returns",
  "/settings/shop",
];
const DRAWN_TABLE_ROUTES = new Set(["/cashier/returns"]);
// Real-content readiness per route: a marker only the loaded page renders
// (its data landed), never its loading skeleton. Geometry measured on a
// skeleton is geometry of a page nobody sees — the shell, the route
// Suspense fallback and each page's own loading state all render <main>
// with plausible padding before any content arrives. The mocks above
// return empty data, so e.g. products' marker is its empty-catalog state.
const READY = {
  "/dashboard": (page) => page.getByTestId("apparel-dashboard"),
  "/customers": (page) => page.locator("main table thead"),
  "/cashier/sales": (page) => page.locator("main table thead"),
  "/cashier/shifts": (page) => page.getByTestId("ledger-summary-strip"),
  "/cashier/products": (page) => page.getByTestId("catalog-add-product-empty"),
  "/cashier/inventory": (page) => page.locator("main table thead"),
  "/cashier/returns": (page) => page.locator("main table tbody tr").first(),
  "/settings/shop": (page) => page.locator("#shop-name"),
};
// Anything still loading inside <main>: page/route skeletons (aria-busy,
// .skeleton/.rs-skeleton), table loading states (aria-busy) and pulse
// placeholders (customers/products/sales skeleton rows and cards).
const LOADING_IN_MAIN =
  'main [aria-busy="true"], main .skeleton, main .rs-skeleton, main .animate-pulse';
const VIEWPORTS = [
  { name: "1920", width: 1920, height: 1080 },
  { name: "1536", width: 1536, height: 864 },
  { name: "1228", width: 1228, height: 800 },
];

async function measure(page) {
  return page.evaluate(() => {
    const main = document.querySelector("main");
    // Settings pages put the frame padding on the wrap around <main>
    // (.rs-settings-mainwrap, 20px), not on <main> itself.
    const frame = main?.closest(".rs-settings-mainwrap") || main;
    const cs = frame ? getComputedStyle(frame) : null;
    const tables = [...document.querySelectorAll("table")].map((t) => {
      const rows = [...t.querySelectorAll("tbody tr")];
      const numbered = rows.filter((r) => /^\s*\d+\s*$/.test(r.querySelector("td")?.textContent || "")).length;
      return { rows: rows.length, numbered };
    });
    return {
      url: location.pathname,
      loading: main
        ? main.querySelectorAll('[aria-busy="true"], .skeleton, .rs-skeleton, .animate-pulse').length
        : -1,
      mainPadding: cs ? [cs.paddingTop, cs.paddingRight, cs.paddingBottom, cs.paddingLeft] : null,
      pageScroll: document.scrollingElement.scrollHeight - window.innerHeight,
      tables,
      overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
    };
  });
}

for (const vp of VIEWPORTS) {
  test(`density geometry @${vp.name}`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    await page.route("**/api/v1/customers**", (r) => r.fulfill({ json: { items: [], summary: { total: 0, vip: 0, active: 0, blocked: 0 }, next_cursor: null } }));
    const report = {};
    for (const route of ROUTES) {
      await page.goto(route, { waitUntil: "domcontentloaded" }).catch(() => {});
      // Measure the rendered page, not its skeleton: the route's own
      // real-content marker must be visible and nothing inside <main> may
      // still be loading (some markers — a table head, the ledger strip,
      // the dashboard root — render around their loading state, so the
      // marker alone does not prove the data landed).
      await READY[route](page).waitFor({ state: "visible", timeout: 20_000 });
      await expect(page.locator(LOADING_IN_MAIN), `${route} still loading`).toHaveCount(0, {
        timeout: 20_000,
      });
      if (DRAWN_TABLE_ROUTES.has(route)) {
        await expect
          .poll(() => page.locator("table tbody tr").count(), { timeout: 15_000 })
          .toBeGreaterThanOrEqual(10);
      }
      // Two valid measurements 600ms apart: the shell remounts while auth
      // and the active app resolve, so a single sighting of <main> can be
      // a page that is already being replaced — and a remount can briefly
      // bring the skeleton back, so both measurements must be
      // skeleton-free, on this route, with a real <main>.
      let m = null;
      await expect
        .poll(
          async () => {
            const first = await measure(page);
            if (first.url !== route || first.mainPadding === null || first.loading !== 0) return false;
            await page.waitForTimeout(600);
            m = await measure(page);
            return m.url === route && m.mainPadding !== null && m.loading === 0;
          },
          { timeout: 20_000 },
        )
        .toBe(true);
      report[route] = m;
      const dir = process.env.DENSITY_SCREENS;
      if (dir) {
        fs.mkdirSync(dir, { recursive: true });
        await page.screenshot({ path: path.join(dir, `${route.replaceAll("/", "_") || "_root"}-${vp.name}.png`) });
      }
      // Comfortable card spacing around page content.
      expect(m.mainPadding, `${route} main element`).not.toBeNull();
      expect(parseFloat(m.mainPadding[0]), `${route} main top padding`).toBeGreaterThanOrEqual(16);
      expect(m.overflowX, `${route} horizontal overflow`).toBeLessThanOrEqual(1);
      if (DRAWN_TABLE_ROUTES.has(route)) {
        expect(m.tables.length, `${route} drawn tables`).toBeGreaterThanOrEqual(1);
        for (const t of m.tables) {
          expect(t.rows, `${route} table rows`).toBeGreaterThanOrEqual(10);
          expect(t.numbered, `${route} numbered rows`).toBeGreaterThanOrEqual(10);
        }
      }
    }
    const dir = process.env.DENSITY_SCREENS;
    if (dir) fs.writeFileSync(path.join(dir, `geometry-${vp.name}.json`), JSON.stringify(report, null, 2));
  });
}
