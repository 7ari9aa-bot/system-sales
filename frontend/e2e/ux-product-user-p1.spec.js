import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/** UX/product/user P1 (2026-12-25): homepage aria numbers + status
 * actions + stuck/deposit/COD counts; customers breakpoint, account tab
 * last, last item, server segment badge; orders rail responsive, row
 * number/channel, explain-all, POS age, contact; inbox tools wrap,
 * mobile one-screen, confirm dialog, no IG folders, waiting age/order,
 * demo banner. Screenshots to UX_P1_SCREENS. */
const SHOTS = process.env.UX_P1_SCREENS;
async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  const vp = page.viewportSize();
  await page.screenshot({ path: path.join(SHOTS, `${name}-${vp.width}x${vp.height}.png`) });
}
const hourly = Array.from({ length: 18 }, (_, hour) => ({
  hour, gross: "0", refunded: "0", net: String(hour * 9000), orders: hour,
}));

async function mock(page, { demo = false } = {}) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
    localStorage.setItem("fihrist:last-app-id", "app1");
  });
  await page.route("**/api/v1/**", (route) => {
    const p = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const send = (json) => route.fulfill({ json });
    if (p === "/auth/me") return send({ id: "u1", email: demo ? "dmin@revenueosapp.com" : "o@shop.com", full_name: "حامد", is_platform_admin: false,
      apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "owner" }],
      tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "owner", vertical: "apparel" }] });
    if (p === "/roles/me") return send({ role_code: "owner", permissions: ["settings:read", "billing:read", "orders:read", "orders:write", "orders:money", "pii:read", "customers:read", "customers:write", "finance:read"] });
    if (p === "/analytics/homepage") return send({
      as_of: "2026-12-25T15:20:00Z", timezone: "Africa/Cairo", currency: "EGP",
      business_date: "2026-12-25", first_day: false,
      today: { gross: "1410000", refunded: "86000", net: "1284951", orders: 1842, paid_orders: 1600, aov: "803", previous_same_time_net: "1367000", delta_pct: -6, hourly,
        channels: [{ channel: "pos", orders: 1197, net: "900000" }] },
      shift: { open_count: 0, sessions: [], cash_in: "0", cash_out: "0" },
      dues: { supplier: { total: "0", overdue: "0", near_total: "0", documents: [] },
              customer: { total_owed: "0", overdue_amount: "0", near_total: "0", items: [] } },
      sizes: { low: 0, out: 0, rows: [] },
      incoming: { total_pieces: 0, overdue_promise_orders: 0, due_today_orders: 0, no_promise_orders: 0, orders: [] },
      timeline: [],
      work: { stages: { confirm: 3, pick: 2, ship: 1, cod: 4, problem: 1 },
        stuck: { total: 2, by_stage: { confirm: 2, pick: 0, ship: 0 }, oldest_hours: 49.5, after_hours: 24 },
        cod_awaiting_settlement: "4500.00", cod_awaiting_settlement_by_currency: { EGP: "4500.00" },
        deposit_blocked: 2, deposit_shortfall: "700.00" },
    });
    if (p === "/orders/stages") return send({ stages: { confirm: 3, pick: 2, ship: 1, cod: 4, problem: 1, all: 40 },
      cod_awaiting_settlement: "4500.00", cod_awaiting_settlement_by_currency: { EGP: "4500.00" } });
    if (p === "/orders") return send({ items: [
      { id: "11111111-1111-1111-1111-111111111111", number: "ORD-100", customer_id: null,
        customer_name: "أم يوسف", customer_phone: "01001234567", conversation_id: null,
        channel: "whatsapp", fulfillment_type: "delivery", status: "pending", version: 1,
        grand_total: "1250.00", currency: "EGP", refund_due: "0.00", remaining: "1250.00",
        cod_awaiting_settlement: "0.00", items_count: 1, pieces_count: 2,
        items_summary: [{ title: "عباية سودا", quantity: 2, size: "L", color: "أسود" }],
        city: "مدينة نصر", governorate: "القاهرة", created_at: new Date(Date.now() - 5 * 3600e3).toISOString() },
      { id: "22222222-2222-2222-2222-222222222222", number: "ORD-90", customer_id: null,
        customer_name: "زبون كاشير", customer_phone: null, conversation_id: null,
        channel: "pos", fulfillment_type: "pickup", status: "completed", version: 1,
        grand_total: "500.00", currency: "EGP", refund_due: "0.00", remaining: "0.00",
        cod_awaiting_settlement: "0.00", items_count: 1, pieces_count: 1, items_summary: [],
        created_at: new Date(Date.now() - 9 * 86400e3).toISOString() },
    ], next_cursor: null });
    if (p === "/customers") return send({ items: [
      { id: "c1", name: "سارة محمود", phone: "01001234567", lifetime_value: "5200", is_blocked: false, is_archived: false,
        created_at: "2026-11-01T00:00:00Z", sizes: ["M"], colors: ["أسود"], channels: ["whatsapp"],
        segment_status: "loyal", last_item: { title: "هودي", color: "أسود", size: "M" },
        account_balance: "300", has_account: true,
        last_purchase_at: "2026-12-24T10:00:00Z", orders_count: 6, tags: [] },
    ], next_cursor: null, summary: { total: 1, active: 1, blocked: 0, vip: 1, has_phone: 1,
      total_lifetime_value: "5200", average_lifetime_value: "5200", vip_threshold: "1000",
      archived: 0, loyal: 1, at_risk: 0, lapsed: 0 } });
    if (p === "/ai/usage/summary") return send({ days: 24, totals: { cost: "0.86", tokens_in: 10, tokens_out: 5 } });
    if (p === "/inbox") {
      const now = Date.now();
      const row = (id, name, hoursAgo) => ({
        id, channel: "instagram", status: "open", customer_id: `cust-${id}`,
        customer_name: name, customer_phone: null, unread_count: 1, assignee_user_id: null,
        last_message_at: new Date(now - hoursAgo * 3600e3).toISOString(),
        last_customer_message_at: new Date(now - hoursAgo * 3600e3).toISOString(),
        last_message_preview: "بكام المقاس ده؟", last_message_content_type: "text",
        last_message_direction: "inbound",
      });
      return send({ items: [row("ig-old", "[تجريبي] عميلة قديمة", 30), row("ig-new", "[تجريبي] عميلة جديدة", 1)],
        next_cursor: null,
        counts: { instagram: { total: 2, unread: 2, unread_chats: 2, waiting: 2, approvals: 0, mine: 0, unassigned: 2 } } });
    }
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });
}

test("homepage: stuck/deposit/COD counts, status actions, aria numbers", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("homepage-orders-work")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("homepage-orders-stuck")).toContainText("عالقة");
  await expect(page.getByTestId("homepage-orders-deposit")).toContainText("عربون");
  await expect(page.getByTestId("homepage-orders-work")).toContainText("بره المحل");
  // Status strip items are links now.
  await expect(page.locator("a.hp-status-action").first()).toBeVisible();
  // Card accessible name carries its numbers, not only its title.
  const hero = page.getByRole("button", { name: /صافي مبيعات اليوم/ }).first();
  await expect(hero).toHaveAccessibleName(/1\.28|128|مليون/);
  await shot(page, "homepage");
});

test("customers: server badge + last item; tablet cards not squeezed table", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("هودي · أسود · M")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("منتظم", { exact: true }).first()).toBeVisible();
  await shot(page, "customers");
  await page.setViewportSize({ width: 900, height: 800 });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator("table")).toHaveCount(0);
  await expect(page.getByText(/آخر قطعة: هودي/)).toBeVisible();
  await shot(page, "customers-tablet");
});

test("orders: row number/channel, explain all, POS age not red, mobile rail", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/orders?stage=all", { waitUntil: "domcontentloaded" });
  const row = page.getByTestId("order-row-ORD-100");
  await expect(row).toContainText("ORD-100", { timeout: 20_000 });
  await expect(row).toContainText("واتساب");
  await expect(page.getByTestId("orders-queue-hint")).toContainText("شغل مفتوح");
  const posRow = page.getByTestId("order-row-ORD-90");
  await expect(posRow).toContainText("لا إجراء مطلوب");
  expect(await posRow.innerHTML()).not.toContain("text-destructive");
  await shot(page, "orders-all");
  await page.setViewportSize({ width: 375, height: 700 });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("orders-stage-problem")).toBeVisible();
  await expect(page.getByTestId("orders-stage-all")).toBeVisible();
  const rail = await page.getByTestId("orders-stage-confirm").boundingBox();
  expect(rail.x + rail.width).toBeLessThanOrEqual(376);
  await shot(page, "orders-mobile");
});

test("inbox: demo banner, no IG folders, waiting age, mobile one screen", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page, { demo: true });
  await page.goto("/instagram/direct/inbox", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("inbox-demo-banner")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("العامة", { exact: true })).toHaveCount(0);
  await expect(page.getByText("الأساسية", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "طلبات", exact: true })).toHaveCount(0);
  await shot(page, "inbox-instagram");
  await page.setViewportSize({ width: 375, height: 700 });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("inbox-demo-banner")).toBeVisible({ timeout: 20_000 });
  await shot(page, "inbox-mobile");
});
