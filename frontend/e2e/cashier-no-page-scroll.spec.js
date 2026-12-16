import { expect, test } from "@playwright/test";
import { mockCashierDay } from "./support/cashierDay.js";

// Sell and exchange are fixed-height work surfaces: the page must never scroll vertically, even
// with a long invoice; only the tables inside may scroll. Returns is deliberately NOT one (HAMED):
// its two tables are one fixed size with all 10 rows visible and the totals flow below them, so
// the PAGE scrolls rather than a table shrinking — what must hold there is that a long invoice
// scrolls inside the tables and never grows them. Measured on the REAL screens (a started day is
// mocked), at laptop / desktop / phone sizes, after adding 40 more rows.
const SCREENS = ["/cashier/pos", "/cashier/exchanges"];
const VIEWPORTS = [
  { name: "small laptop", width: 1280, height: 640 },
  { name: "laptop", width: 1366, height: 768 },
  { name: "wide 2xl", width: 1600, height: 900 },
  { name: "full hd", width: 1920, height: 1080 },
  { name: "phone", width: 390, height: 780 },
];

for (const vp of VIEWPORTS) {
  test(`no page scroll on sell / return / exchange at ${vp.name} (${vp.width}x${vp.height})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    for (const route of SCREENS) {
      await page.goto(route, { waitUntil: "networkidle" });
      await expect(page.locator(".cashier-root tbody tr").first(), `${route} must show its real table`).toBeVisible({ timeout: 8000 });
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
      expect(m.page, `${route} @${vp.name}: the page scrolls by ${m.page}px`).toBeLessThanOrEqual(1);
      expect(m.main, `${route} @${vp.name}: <main> overflows by ${m.main}px`).toBeLessThanOrEqual(1);
      expect(m.tablesScrolling, `${route} @${vp.name}: long tables must scroll inside themselves`).toBeGreaterThan(0);
    }
  });
}

for (const vp of VIEWPORTS) {
  test(`returns tables stay fixed and scroll inside themselves at ${vp.name} (${vp.width}x${vp.height})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    await page.goto("/cashier/returns", { waitUntil: "networkidle" });
    await expect(page.locator(".cashier-root tbody tr").first(), "returns must show its real table").toBeVisible({ timeout: 8000 });
    await page.waitForTimeout(400); // let the row-fitting settle
    const m = await page.evaluate(() => {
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
        scrollers: scrollers.length,
        grew: scrollers.some((e, i) => e.clientHeight > before[i] + 1),
        scrollingInside: scrollers.filter((e) => e.scrollHeight > e.clientHeight + 2).length,
      };
    });
    expect(m.scrollers, `returns @${vp.name}: both tables must have their own scroll viewport`).toBeGreaterThanOrEqual(2);
    expect(m.grew, `returns @${vp.name}: a long invoice grew a table instead of scrolling inside it`).toBe(false);
    expect(m.scrollingInside, `returns @${vp.name}: long tables must scroll inside themselves`).toBeGreaterThanOrEqual(2);
  });
}
