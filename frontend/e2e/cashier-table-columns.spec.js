import { expect, test } from "@playwright/test";
import { mockCashierDay } from "./support/cashierDay.js";

// The row number and the line total must always be readable: a 3-digit row number and a 6-figure
// total are never clipped, and NO table — POS, returns or exchange — needs a sideways scroll to
// reach the total column, at a 1024 till included. The return/exchange columns carry narrow
// container widths (returnTableLayout.js) so the whole table fits; the product-name column must
// stay readable (never crushed to 0) and no header may truncate.
const SCREENS = ["/cashier/pos", "/cashier/returns", "/cashier/exchanges"];
const VIEWPORTS = [[1024, 576], [1280, 640], [1366, 768], [1920, 1080]];

for (const [w, h] of VIEWPORTS) {
  test(`row number and total are fully visible at ${w}x${h}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await mockCashierDay(page);
    for (const route of SCREENS) {
      await page.goto(route, { waitUntil: "networkidle" });
      await expect(page.locator(".cashier-root tbody tr").first()).toBeVisible({ timeout: 8000 });
      const r = await page.evaluate(() =>
        [...document.querySelectorAll(".cashier-root table")].map((t) => {
          const ths = [...t.querySelectorAll("thead th")];
          const ti = ths.findIndex((th) => ["الإجمالي", "Total"].includes(th.textContent.trim()));
          if (ti < 0) return null;
          const rows = [...t.querySelectorAll("tbody tr")];
          rows.forEach((tr, i) => {
            const tds = tr.querySelectorAll("td");
            if (tds.length < 8 || ti < 0 || !tds[ti]) return;
            tds[0].textContent = String(100 + i);
            tds[ti].textContent = "123,456.00 ج.م";
          });
          const clipped = (td) => td.scrollWidth > td.clientWidth + 1;
          const box = t.parentElement;
          const nameTh = ths[2];
          return {
            totalColumn: ti,
            rowNoClipped: rows.some((tr) => tr.querySelectorAll("td").length > ti && clipped(tr.querySelectorAll("td")[0])),
            totalClipped: rows.some((tr) => tr.querySelectorAll("td").length > ti && clipped(tr.querySelectorAll("td")[ti])),
            sideScroll: box.scrollWidth > box.clientWidth + 1,
            nameWidth: nameTh ? nameTh.clientWidth : 0,
            headerClipped: ths.filter((th) => th.scrollWidth > th.clientWidth + 1).map((th) => th.textContent.trim()),
          };
        }),
      );
      for (const t of r.filter(Boolean)) {
        expect(t.totalColumn, `${route}: a table lost its total (الإجمالي/Total) column`).toBeGreaterThan(-1);
        expect(t.rowNoClipped, `${route} @${w}: the row number is clipped`).toBe(false);
        expect(t.totalClipped, `${route} @${w}: the total is clipped`).toBe(false);
        expect(t.sideScroll, `${route} @${w}: the table scrolls sideways`).toBe(false);
        expect(t.nameWidth, `${route} @${w}: the product-name column is crushed to ${t.nameWidth}px`).toBeGreaterThanOrEqual(64);
        expect(t.headerClipped, `${route} @${w}: truncated headers`).toEqual([]);
      }
    }
  });
}
