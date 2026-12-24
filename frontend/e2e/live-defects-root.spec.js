import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Live-defect geometry (HAMED 2026-12-24): orb docked inside the
 * left sidebar, customer chips wrap fully visible, compact rows,
 * orders empty is a compact centred message, rail only. Measured on the real app
 * with mocked API data — screenshots to LIVE_DEFECTS_SCREENS.
 */
const SHOTS = process.env.LIVE_DEFECTS_SCREENS;

const customers = Array.from({ length: 5 }, (_, i) => ({
  id: `c${i + 1}`,
  name: `عميل ${i + 1}`,
  phone: `0100${i + 1}123456`,
  email: null,
  lifetime_value: "450",
  is_blocked: false,
  is_archived: false,
  created_at: "2026-12-01T00:00:00Z",
  account_balance: i === 0 ? "450" : "0",
  has_account: i === 0,
  nearest_due_date: i === 0 ? "2026-12-20" : null,
  nearest_due_remaining: i === 0 ? "450" : null,
  overdue_days: i === 0 ? 4 : null,
  last_purchase_at: "2026-12-24T10:00:00Z",
  orders_count: 1,
  tags: [],
}));

const products = Array.from({ length: 10 }, (_, i) => ({
  id: `p${i + 1}`,
  title: `قميص كتان أبيض ${i + 1}`,
  slug: `shirt-${i + 1}`,
  status: "active",
  season: "",
  material: "كتان",
  category_id: null,
  brand_id: null,
  images: [],
  variants: ["M", "L", "XL"].map((size, j) => ({
    id: `v${i}-${j}`,
    sku: `SH-${i + 1}-${size}`,
    barcode: `62200000000${i}${j}`,
    price: "850",
    stock: 3,
    is_active: true,
    option_values: { color: "أبيض", size },
  })),
}));

async function mock(page) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
    localStorage.setItem("fihrist:last-app-id", "app1");
  });
  await page.route("**/api/v1/**", (route) => {
    const p = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const send = (json) => route.fulfill({ json });
    if (p === "/auth/me")
      return send({
        id: "u1", email: "o@shop.com", full_name: "حامد", is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "owner" }],
        tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "owner", vertical: "apparel" }],
      });
    if (p === "/roles/me")
      return send({ role_code: "owner", permissions: ["customers:read", "customers:write", "products:read", "products:write", "settings:read", "settings:write", "billing:read"] });
    if (p === "/analytics/homepage")
      return send({
        as_of: "2026-12-24T19:00:00Z", timezone: "Africa/Cairo", currency: "EGP",
        business_date: "2026-12-24", first_day: false,
        today: { gross: "0", refunded: "0", net: "0", orders: 0, aov: "0", previous_same_time_net: "0", delta_pct: null, hourly: [], channels: [] },
        shift: { open_count: 1, sessions: [{ id: "s1", opened_at: "2026-12-24T12:57:00Z", opening_float: "5", cashier_name: "حامد", register_name: "الكاشير" }], cash_in: "5200", cash_out: "0" },
        dues: { supplier: { total: "0", overdue: "0", documents: [] }, customer: { total_owed: "450", overdue_amount: "450", due_next_7_days: "0", items: [] } },
        sizes: { low: 0, out: 0, rows: [] },
        incoming: { total_pieces: 0, orders: [] },
        timeline: [],
      });
    if (p === "/ai/usage/summary") return send({ days: 24, totals: { cost: "0.85", tokens_in: 100, tokens_out: 50 } });
    if (p === "/customers")
      return send({
        items: customers, next_cursor: null,
        summary: { total: 5, active: 5, blocked: 0, vip: 0, has_phone: 5, total_lifetime_value: "2250", average_lifetime_value: "450", vip_threshold: "1000", archived: 0, debtors: 1, overdue: 1, loyal: 2, at_risk: 0, lapsed: 0, deposits: 0, due_7_days: 0 },
      });
    if (p === "/customer-accounts/receivables/summary")
      return send({ total_owed: "450", debtors: 1, overdue_amount: "450", overdue_count: 1, due_next_7_days: "0", deposits_held: "0" });
    if (p === "/orders/stages")
      return send({ stages: { confirm: 0, pick: 0, ship: 0, cod: 0, problem: 0, all: 2 }, cod_awaiting_settlement: "0" });
    if (p === "/orders") return send({ items: [], next_cursor: null });
    if (p === "/products/page") return send({ items: products, total: 12, has_more: true });
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p.includes("categories") || p.includes("brands") || p.includes("seasons")) return send([]);
    return send({});
  });
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
}

test("orb docked in sidebar; chips wrap; rows compact; empties distribute", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);

  // Homepage (empty cards)
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("homepage-command-centre")).toBeVisible();
  await expect(page.getByTestId("voice-orb-dock")).toBeVisible();
  const orb = await page.evaluate(() => {
    const circle = document.querySelector('[data-testid="floating-voice-circle"]');
    const sidebar = document.querySelector("#main-sidebar");
    const main = document.querySelector("main");
    const c = circle.getBoundingClientRect();
    const s = sidebar.getBoundingClientRect();
    const m = main.getBoundingClientRect();
    return { circle: [c.left, c.right, c.top, c.bottom], sidebarRight: s.right, mainLeft: m.left, docked: Boolean(circle.closest('[data-testid="voice-orb-dock"]')) };
  });
  expect(orb.docked).toBe(true);
  expect(orb.circle[1]).toBeLessThanOrEqual(orb.sidebarRight);
  expect(orb.circle[1]).toBeLessThanOrEqual(orb.mainLeft);
  await shot(page, "home");

  // Customers: chips fully visible, compact rows, NO filler work
  // panel, all 5 rows visible (HAMED 2026-12-25)
  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await expect(page.locator("main table tbody tr").first()).toBeVisible();
  const cust = await page.evaluate(() => {
    const group = document.querySelector('[role="group"][aria-label="تصفية العملاء"]');
    const chips = [...group.querySelectorAll("button")];
    const rows = [...document.querySelectorAll("main table tbody tr")];
    return {
      chipCount: chips.length,
      chipsClipped: chips.filter((b) => b.scrollWidth > b.clientWidth + 1).length,
      groupScrollsX: group.scrollWidth > group.clientWidth + 1,
      rowHeights: rows.map((r) => Math.round(r.getBoundingClientRect().height)),
      panel: Boolean(document.querySelector('[aria-label="شغل العملاء"]')),
      rowsVisible: rows.filter((r) => { const b = r.getBoundingClientRect(); return b.top >= 0 && b.bottom <= window.innerHeight; }).length,
      rowCount: rows.length,
      overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
    };
  });
  expect(cust.chipCount).toBe(11);
  expect(cust.chipsClipped).toBe(0);
  expect(cust.groupScrollsX).toBe(false);
  expect(Math.max(...cust.rowHeights)).toBeLessThanOrEqual(72);
  expect(cust.panel).toBe(false);
  expect(cust.rowCount).toBe(5);
  expect(cust.rowsVisible).toBe(5);
  expect(cust.overflowX).toBeLessThanOrEqual(1);
  await shot(page, "customers");

  // Orders empty: compact centred message only — no workflow
  // filler cards, no duplicate stage cards; the rail is the stages
  // (HAMED 2026-12-25).
  await page.goto("/orders", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("مفيش طلبات في «بانتظار التأكيد»")).toBeVisible();
  await expect(page.getByText("جهّز وغلّف")).toHaveCount(0);
  await expect(page.getByText("سلّم أو اشحن")).toHaveCount(0);
  await expect(page.getByTestId(/^orders-stage-/)).toHaveCount(6);
  await expect(page.getByRole("button", { name: /عرض كل الطلبات/ })).toBeVisible();
  await shot(page, "orders");

  // Products cards fixed height, no quantities
  await page.goto("/cashier/products", { waitUntil: "domcontentloaded" });
  await expect(page.locator("main").getByText(/قميص كتان أبيض 1/).first()).toBeVisible();
  const prod = await page.evaluate(() => {
    const cards = [...document.querySelectorAll("main .group.relative")];
    return {
      cardHeights: cards.slice(0, 5).map((c) => Math.round(c.getBoundingClientRect().height)),
      bodyHasPieces: /قطعة|قطع/.test(document.querySelector("main").textContent),
    };
  });
  expect(Math.max(...prod.cardHeights)).toBeLessThanOrEqual(310);
  expect(prod.bodyHasPieces).toBe(false);
  await shot(page, "products");
});
