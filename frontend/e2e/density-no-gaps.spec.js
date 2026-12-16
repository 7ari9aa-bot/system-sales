import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { mockCashierDay } from "./support/cashierDay.js";

// HAMED cards contract (2026-12-10): separated cards with comfortable
// spacing (the 2-3px no-gaps rule is abandoned — content merged together).
// Drawn tables still show 10 numbered rows.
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
const VIEWPORTS = [
  { name: "1920", width: 1920, height: 1080 },
  { name: "1536", width: 1536, height: 864 },
  { name: "1228", width: 1228, height: 800 },
];

for (const vp of VIEWPORTS) {
  test(`density geometry @${vp.name}`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    await page.route("**/api/v1/customers**", (r) => r.fulfill({ json: { items: [], summary: { total: 0, vip: 0, active: 0, blocked: 0 }, next_cursor: null } }));
    const report = {};
    for (const route of ROUTES) {
      await page.goto(route, { waitUntil: "domcontentloaded" }).catch(() => {});
      await page.waitForTimeout(600);
      const m = await page.evaluate(() => {
        const main = document.querySelector("main");
        const cs = main ? getComputedStyle(main) : null;
        const tables = [...document.querySelectorAll("table")].map((t) => {
          const rows = [...t.querySelectorAll("tbody tr")];
          const numbered = rows.filter((r) => /^\s*\d+\s*$/.test(r.querySelector("td")?.textContent || "")).length;
          return { rows: rows.length, numbered };
        });
        const wrap = main?.parentElement ? getComputedStyle(main.parentElement) : null;
        return {
          url: location.pathname,
          mainPadding: cs ? [String(parseFloat(cs.paddingTop) + parseFloat(wrap?.paddingTop || 0)), cs.paddingRight, cs.paddingBottom, cs.paddingLeft] : null,
          pageScroll: document.scrollingElement.scrollHeight - window.innerHeight,
          tables,
          overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
        };
      });
      report[route] = m;
      const dir = process.env.DENSITY_SCREENS;
      if (dir) {
        fs.mkdirSync(dir, { recursive: true });
        await page.screenshot({ path: path.join(dir, `${route.replaceAll("/", "_") || "_root"}-${vp.name}.png`) });
      }
      // Comfortable card spacing around page content.
      if (m.mainPadding) {
        expect(parseFloat(m.mainPadding[0]), `${route} main top padding`).toBeGreaterThanOrEqual(16);
      }
      expect(m.overflowX, `${route} horizontal overflow`).toBeLessThanOrEqual(1);
      // The 10 numbered rows rule belongs to the drawn tables
      // (returns/exchange). Other tables (customers, sales log) show real
      // rows only, so an empty customers table is not a density failure.
      if (route === "/cashier/returns") {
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
