import { expect, test } from "@playwright/test";
import { mockCashierDay } from "./support/cashierDay.js";

// A slow shared runner (or a cold preview server) can take longer than Playwright's
// 30s default to boot the app and settle the mocked day; the assertions below
// carry their own 30s waits, so the test itself gets room to run them.
test.setTimeout(120_000);

// The returns page shows the original invoice and the return items as two tables of the SAME
// size, each with 10 rows visible and its totals row pinned to the bottom; extra rows scroll
// inside the table while the totals row stays put. Checked on the real screen (a started day
// and a 30-line invoice are mocked), at the wide size where the tables sit side by side.
async function openReturn(page, mockOpts) {
  await page.setViewportSize({ width: 1600, height: 900 });
  await mockCashierDay(page, mockOpts);
  await page.goto("/cashier/returns", { waitUntil: "networkidle" });
  const main = page.locator("main:has(.cashier-root)");
  const search = main.getByRole("textbox", { name: "بحث عن الفاتورة الأصلية" });
  // The search is read-only until the working session loads; under load that takes a while,
  // and filling a read-only input times out instead of waiting.
  await expect(search).toBeEditable({ timeout: 30000 });
  await search.fill("INV-1");
  await search.press("Enter", { timeout: 30000 });
  await expect(main.getByRole("button", { name: "إرجاع صنف 1", exact: true })).toBeVisible({ timeout: 30000 });
  return main;
}

// The card holding a table, found by its heading: the only rounded-2xl card whose heading
// paragraph carries that text (the search label mentions the invoice too, so the heading
// paragraph — not any text match — is what identifies the card). The inner locator is rooted
// at the page, not at main: a main-scoped inner locator never matches inside a `has` filter.
const card = (main, heading) => main.locator("div.rounded-2xl", { has: main.page().locator("p.font-heading", { hasText: heading }) }).first();

async function visibleRowCount(main, heading) {
  const c = card(main, heading);
  const head = await c.locator("thead").boundingBox();
  const foot = await c.locator("tfoot").boundingBox();
  const rows = await c.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => tr.getBoundingClientRect().toJSON()));
  // A body row counts only while it is not hidden behind the sticky header or the sticky
  // totals footer: the row just below the fold sits exactly under the footer and is not seen.
  return rows.filter((r) => r.top >= head.y + head.height - 1 && r.bottom <= foot.y + 1).length;
}

// Pick the first n invoice lines. Rows below the fold are scrolled into view instantly
// first: the browser's own scroll-into-view waits on the element settling, which under load
// times out even though the row is reachable.
async function pickItems(main, n) {
  for (let i = 1; i <= n; i++) {
    const btn = main.getByRole("button", { name: `إرجاع صنف ${i}`, exact: true });
    await btn.evaluate((el) => el.scrollIntoView({ block: "nearest", behavior: "instant" }));
    await btn.click({ timeout: 15000 });
  }
}

async function totalsPinned(main, heading) {  const c = card(main, heading);
  const scroll = c.locator("div.overflow-auto");
  await scroll.evaluate((el) => { el.scrollTop = el.scrollHeight; });
  const box = await scroll.boundingBox();
  const foot = await c.locator("tfoot").boundingBox();
  expect(foot, `${heading}: totals row must stay visible after scrolling`).not.toBeNull();
  expect(Math.abs(foot.y + foot.height - (box.y + box.height)), `${heading}: totals row must sit at the bottom of the table`).toBeLessThanOrEqual(2);
  const firstRow = await c.locator("tbody tr").first().boundingBox();
  expect(firstRow.y, `${heading}: the body must actually have scrolled`).toBeLessThan(box.y + 1);
}

test("both return tables are the same size with 10 rows visible", async ({ page }) => {
  const main = await openReturn(page);
  const original = await card(main, "الفاتورة الأصلية").boundingBox();
  const items = await card(main, "أصناف المرتجع").boundingBox();
  expect(Math.abs(original.height - items.height), "the two tables must be the same height").toBeLessThanOrEqual(1);
  expect(Math.abs(original.width - items.width), "the two tables must be the same width").toBeLessThanOrEqual(1);
  // Side by side at 1600px (HAMED 2026-12-23: الجدولين جمب بعض مش تحت بعض):
  // same top edge, disjoint horizontal spans — not stacked.
  expect(Math.abs(original.y - items.y), "the two tables must sit side by side, not stacked").toBeLessThanOrEqual(1);
  expect(original.x + original.width <= items.x + 1 || items.x + items.width <= original.x + 1, "the two tables must be in separate columns").toBe(true);
  expect(await visibleRowCount(main, "الفاتورة الأصلية"), "original table shows 10 rows").toBe(10);
  expect(await visibleRowCount(main, "أصناف المرتجع"), "items table shows 10 rows").toBe(10);
});

test("the totals row stays pinned while more than 10 rows scroll", async ({ page }) => {
  const main = await openReturn(page);
  await totalsPinned(main, "الفاتورة الأصلية");
  await pickItems(main, 11);
  await expect(main.getByRole("button", { name: "حذف صنف 11", exact: true })).toBeVisible();
  await totalsPinned(main, "أصناف المرتجع");
});

test("the settlement summary box is compact: the refund note is collapsed", async ({ page }) => {
  const main = await openReturn(page);
  await expect(main.getByText("النقدي يخرج من درج الوردية")).toBeHidden();
  await expect(main.locator("details", { hasText: "طريقة الرد" })).toHaveCount(1);
  const bar = main.locator("div.rounded-lg", { has: main.page().getByText("قيمة المرتجع (تقدير)", { exact: true }) }).first();
  const box = await bar.boundingBox();
  expect(box.height, "the settlement bar must fit on one row").toBeLessThanOrEqual(100);
});

// The sold variant was size M, colour black, bought by a named customer: both tables must
// show the size and colour (not just the SKU), and the invoice must be named for its buyer.
test("size, colour and the buyer's name travel into both tables", async ({ page }) => {
  const lines = Array.from({ length: 30 }, (_, i) => ({ variant_id: `v-${i}`, title: `صنف ${i + 1}`, sku: `SKU-${i}`, quantity: 2, unit_price: "50.00", total: "100.00", returned_qty: 0, ...(i === 0 ? { size: "M", color: "أسود" } : {}) }));
  const main = await openReturn(page, { lines, customerName: "عميل اختبار لونا" });
  await expect(main.getByText("عميل اختبار لونا")).toBeVisible();
  const original = card(main, "الفاتورة الأصلية");
  await expect(original.locator("tbody tr").first().getByText("M", { exact: true })).toBeVisible();
  await expect(original.locator("tbody tr").first().getByText("أسود", { exact: true })).toBeVisible();
  await main.getByRole("button", { name: "إرجاع صنف 1", exact: true }).click();
  const items = card(main, "أصناف المرتجع");
  await expect(items.locator("tbody tr").first().getByText("M", { exact: true })).toBeVisible();
  await expect(items.locator("tbody tr").first().getByText("أسود", { exact: true })).toBeVisible();
});

test("empty tables show numbered scaffold rows before any invoice loads", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await mockCashierDay(page);
  await page.goto("/cashier/returns", { waitUntil: "networkidle" });
  const main = page.locator("main:has(.cashier-root)");
  // The tables mount with the page, but only once the session has loaded is the app
  // settled enough to read them under load.
  await expect(main.getByRole("textbox", { name: "بحث عن الفاتورة الأصلية" })).toBeEditable({ timeout: 30000 });
  await expect(main.locator("tbody tr").first()).toBeVisible();
  const firstCells = await main.evaluate(() =>
    [...document.querySelectorAll("main .cashier-root tbody tr")].map((tr) => tr.querySelector("td")?.textContent?.trim() ?? ""),
  );
  // The density contract (ReturnTablesLayout.test.jsx): exactly 10 numbered
  // slots per table even when empty, "—" in every other cell.
  expect(firstCells).toEqual([...Array(10)].map((_, i) => String(i + 1)).concat([...Array(10)].map((_, i) => String(i + 1))));
});

test("the tables never overlap: no table scrolls sideways after picking", async ({ page }) => {
  const main = await openReturn(page);
  await pickItems(main, 11);
  await expect(main.getByRole("button", { name: "حذف صنف 11", exact: true })).toBeVisible();
  const overflow = await main.evaluate(() =>
    [...document.querySelectorAll("main .cashier-root div.overflow-auto")].map((el) => el.scrollWidth - el.clientWidth),
  );
  for (const extra of overflow) expect(extra, "a table wider than its card spills over the other table").toBeLessThanOrEqual(1);
  const a = await card(main, "الفاتورة الأصلية").boundingBox();
  const b = await card(main, "أصناف المرتجع").boundingBox();
  const intersects = a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  expect(intersects, "the two table cards must not overlap").toBe(false);
});
