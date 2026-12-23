import { expect, test } from "@playwright/test";
import { mockCashierDay } from "./support/cashierDay.js";

// Sell is a fixed-height work surface: the page must never scroll vertically, even with a
// long invoice; only the table inside may scroll. Returns and exchange joined it at lg
// (HAMED 2026-12-23, "انا بتكلم علي سكرول الصفحة كلها"): side by side from 1024px, the
// page fills the viewport exactly — document height == viewport, no whole-page scroll, no
// dead space — and each table keeps its OWN internal scroll. Below lg the tables stack
// taller than a phone viewport, so the page scrolls there and the sticky actions bar
// keeps the complete button on screen. Measured on the REAL screens (a started day is
// mocked), at till / laptop / desktop / phone sizes, after adding 40 more rows.
const VIEWPORTS = [
  { name: "small till", width: 1024, height: 576 },
  { name: "small laptop", width: 1280, height: 640 },
  { name: "laptop", width: 1366, height: 768 },
  { name: "wide 2xl", width: 1600, height: 900 },
  { name: "full hd", width: 1920, height: 1080 },
  { name: "user screenshot", width: 1920, height: 852 },
  { name: "phone", width: 390, height: 780 },
];

for (const vp of VIEWPORTS) {
  test(`no page scroll on sell at ${vp.name} (${vp.width}x${vp.height})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    await page.goto("/cashier/pos", { waitUntil: "networkidle" });
    await expect(page.locator(".cashier-root tbody tr").first(), "pos must show its real table").toBeVisible({ timeout: 8000 });
    await page.waitForTimeout(400); // let the row-fitting settle
    const m = await page.evaluate(() => {
      document.querySelectorAll(".cashier-root tbody").forEach((tb) => {
        const tr = tb.querySelector("tr");
        if (tr) for (let i = 0; i < 40; i++) tb.appendChild(tr.cloneNode(true));
      });
      const main = document.querySelector("main:has(.cashier-root)");
      return {
        page: document.scrollingElement.scrollHeight - window.innerHeight,
        main: main.scrollHeight - main.clientHeight,
        tablesScrolling: [...document.querySelectorAll(".cashier-root *")].filter((e) => {
          const o = getComputedStyle(e).overflowY;
          return (o === "auto" || o === "scroll") && e.scrollHeight > e.clientHeight + 2;
        }).length,
      };
    });
    expect(m.page, `pos @${vp.name}: the page scrolls by ${m.page}px`).toBeLessThanOrEqual(1);
    expect(m.main, `pos @${vp.name}: <main> overflows by ${m.main}px`).toBeLessThanOrEqual(1);
    expect(m.tablesScrolling, `pos @${vp.name}: long tables must scroll inside themselves`).toBeGreaterThan(0);
  });
}

const STACKED = [
  { route: "/cashier/returns", complete: /اعتماد المرتجع|Approve return/ },
  { route: "/cashier/exchanges", complete: /إتمام الاستبدال|Complete exchange/ },
];

for (const vp of VIEWPORTS) {
  test(`return / exchange tables stay fixed, nothing clipped, complete button on screen at ${vp.name} (${vp.width}x${vp.height})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    for (const { route, complete } of STACKED) {
      await page.goto(route, { waitUntil: "networkidle" });
      await expect(page.locator(".cashier-root tbody tr").first(), `${route} must show its real table`).toBeVisible({ timeout: 8000 });
      await page.waitForTimeout(400); // let the row-fitting settle

      // The complete button must be reachable: on screen as rendered (sticky bar), with no
      // scrolling needed — a clipped button below an overflow-hidden shell fails here even
      // though such a page also reports "no page scroll".
      const button = page.getByRole("button", { name: complete }).first();
      await expect(button, `${route} @${vp.name}: complete button must exist`).toBeVisible();
      const box = await button.boundingBox();
      expect(box, `${route} @${vp.name}: complete button has no box`).not.toBeNull();
      expect(box.y, `${route} @${vp.name}: complete button starts above the viewport`).toBeGreaterThanOrEqual(0);
      expect(
        box.y + box.height,
        `${route} @${vp.name}: complete button is clipped below the viewport (bottom ${Math.round(box.y + box.height)} > ${vp.height})`,
      ).toBeLessThanOrEqual(vp.height + 1);

      const m = await page.evaluate(() => {
        const main = document.querySelector("main:has(.cashier-root)");
        const scrollers = [...document.querySelectorAll(".cashier-root *")].filter((e) => {
          const o = getComputedStyle(e).overflowY;
          return (o === "auto" || o === "scroll") && e.querySelector("tbody");
        });
        const before = scrollers.map((e) => e.clientHeight);
        document.querySelectorAll(".cashier-root tbody").forEach((tb) => {
          const tr = tb.querySelector("tr");
          if (tr) for (let i = 0; i < 40; i++) tb.appendChild(tr.cloneNode(true));
        });
        return {
          page: document.scrollingElement.scrollHeight - window.innerHeight,
          main: main.scrollHeight - main.clientHeight,
          scrollers: scrollers.length,
          grew: scrollers.some((e, i) => e.clientHeight > before[i] + 1),
          scrollingInside: scrollers.filter((e) => e.scrollHeight > e.clientHeight + 2).length,
        };
      });
      if (vp.width >= 1024) {
        expect(m.page, `${route} @${vp.name}: the whole page scrolls by ${m.page}px`).toBeLessThanOrEqual(1);
        expect(m.main, `${route} @${vp.name}: <main> overflows by ${m.main}px`).toBeLessThanOrEqual(1);
      }
      expect(m.scrollers, `${route} @${vp.name}: both tables must have their own scroll viewport`).toBeGreaterThanOrEqual(2);
      expect(m.grew, `${route} @${vp.name}: a long invoice grew a table instead of scrolling inside it`).toBe(false);
      expect(m.scrollingInside, `${route} @${vp.name}: long tables must scroll inside themselves`).toBeGreaterThanOrEqual(2);
    }
  });
}
