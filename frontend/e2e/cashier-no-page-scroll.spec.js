import { expect, test } from "@playwright/test";
import { mockCashierDay } from "./support/cashierDay.js";

// Sell is a fixed-height work surface: the page must never scroll vertically, even with a
// long invoice; only the table inside may scroll. Returns and exchange are deliberately NOT
// fixed surfaces (HAMED): their two tables are one fixed size with all 10 rows visible and
// stack below 1024px, so the stacked content is taller than a laptop viewport and the PAGE
// scrolls rather than a table shrinking. What must hold there is stronger than "no scroll":
// nothing is clipped — a long invoice scrolls inside the tables without growing them, and
// the complete button is actually on screen (the sticky actions bar), not stranded below an
// overflow-hidden shell with no scroll to reach it. Measured on the REAL screens (a started
// day is mocked), at till / laptop / desktop / phone sizes, after adding 40 more rows.
const VIEWPORTS = [
  { name: "small till", width: 1024, height: 576 },
  { name: "small laptop", width: 1280, height: 640 },
  { name: "laptop", width: 1366, height: 768 },
  { name: "wide 2xl", width: 1600, height: 900 },
  { name: "full hd", width: 1920, height: 1080 },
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
      expect(m.scrollers, `${route} @${vp.name}: both tables must have their own scroll viewport`).toBeGreaterThanOrEqual(2);
      expect(m.grew, `${route} @${vp.name}: a long invoice grew a table instead of scrolling inside it`).toBe(false);
      expect(m.scrollingInside, `${route} @${vp.name}: long tables must scroll inside themselves`).toBeGreaterThanOrEqual(2);
    }
  });
}

// HAMED 2026-12-23: returns tables side by side from 1024px (the old
// 1800px breakpoint stacked them on his 1920x852 screen), and bottom
// scroll room at least the sticky actions bar + gap so the totals card
// and second table scroll fully clear of the bar.
for (const vp of [
  { name: "his screen", width: 1920, height: 852 },
  { name: "small till", width: 1024, height: 576 },
]) {
  test(`returns tables side by side, content clears sticky bar at ${vp.name} (${vp.width}x${vp.height})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await mockCashierDay(page);
    await page.goto("/cashier/returns", { waitUntil: "networkidle" });
    await expect(page.locator(".pair-tables")).toBeVisible({ timeout: 8000 });
    await page.waitForTimeout(400);

    const original = await page.locator(".pair-original").boundingBox();
    const items = await page.locator(".pair-items").boundingBox();
    expect(original, "original table column has no box").not.toBeNull();
    expect(items, "items table column has no box").not.toBeNull();
    expect(Math.abs(original.y - items.y), "tables are stacked, not side by side").toBeLessThanOrEqual(2);
    const disjoint =
      original.x + original.width <= items.x + 1 || items.x + items.width <= original.x + 1;
    expect(disjoint, "table columns overlap").toBe(true);

    await page.evaluate(() => {
      const scroller = document.querySelector("main:has(.cashier-root)") || document.scrollingElement;
      scroller.scrollTop = scroller.scrollHeight;
      window.scrollTo(0, document.body.scrollHeight);
    });
    await page.waitForTimeout(400);
    const m = await page.evaluate(() => {
      const bar = [...document.querySelectorAll(".cashier-root .sticky")].find((e) =>
        e.querySelector("button"),
      );
      const root = document.querySelector(".pair-tables").parentElement;
      return {
        paddingBottom: parseFloat(getComputedStyle(root).paddingBottom),
        barHeight: bar ? bar.getBoundingClientRect().height : 0,
        barTop: bar ? bar.getBoundingClientRect().top : 0,
        tablesBottom: document.querySelector(".pair-tables").getBoundingClientRect().bottom,
      };
    });
    expect(m.paddingBottom, "bottom padding must cover sticky bar + gap").toBeGreaterThanOrEqual(m.barHeight + 12);
    expect(m.tablesBottom, "tables still hidden under the sticky bar at max scroll").toBeLessThanOrEqual(m.barTop + 1);
  });
}
