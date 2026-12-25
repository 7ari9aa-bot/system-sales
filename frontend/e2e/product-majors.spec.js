import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/** Product majors PM01-10 (inferred list, 2026-12-25): homepage orders
 * work strip + paid invoices + broken promise, orders row items/contact,
 * customers segment basis + honest badge. Screenshots to PRODUCT_MAJORS_SCREENS. */
const SHOTS = process.env.PRODUCT_MAJORS_SCREENS;
async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
}
const hourly = Array.from({ length: 18 }, (_, hour) => ({
  hour, gross: String(hour * 4000), refunded: "0",
  net: String(hour < 9 ? 0 : (hour - 8) * 12000), orders: hour < 9 ? 0 : hour * 9,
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
    if (p === "/auth/me") return send({ id: "u1", email: "o@shop.com", full_name: "حامد", is_platform_admin: false,
      apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "owner" }],
      tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "owner", vertical: "apparel" }] });
    if (p === "/roles/me") return send({ role_code: "owner", permissions: ["settings:read", "billing:read", "orders:read", "orders:write", "orders:money", "pii:read", "customers:read", "customers:write"] });
    if (p === "/analytics/homepage") return send({
      as_of: "2026-12-25T15:20:00Z", timezone: "Africa/Cairo", currency: "EGP",
      business_date: "2026-12-25", first_day: false,
      today: { gross: "1410000", refunded: "86000", net: "1284951", orders: 1842, paid_orders: 1600, aov: "803", previous_same_time_net: "1367000", delta_pct: -6, hourly,
        channels: [{ channel: "pos", orders: 1197, net: "900000" }, { channel: "whatsapp", orders: 294, net: "200000" }] },
      shift: { open_count: 1, sessions: [{ id: "s1", opened_at: "2026-12-25T12:57:00Z", cashier_name: "محمود عبد الفتاح", register_name: "الكاشير الرئيسي" }], cash_in: "176200", cash_out: "52800" },
      dues: { supplier: { total: "294000", overdue: "50000", near_total: "294000", documents: [{ id: "d1", number: "INV-9", supplier_name: "شركة النيل للملابس", balance: "294000", due_date: "2026-12-20", days_overdue: 5 }] },
              customer: { total_owed: "120000", overdue_amount: "0", near_total: "86300", items: [] } },
      sizes: { low: 1, out: 1, rows: [
        { variant_id: "v1", product_name: "هودي أسود", size: "L", color: "أسود", on_hand: 0, sold_7d: 21, returned_7d: 5, coverage_days: 0, revenue_7d: "42000", incoming: 40, status: "out" },
        { variant_id: "v2", product_name: "جاكيت جينز", size: "M", color: "أزرق", on_hand: 3, sold_7d: 14, returned_7d: 0, coverage_days: 1.5, revenue_7d: "38000", incoming: 0, status: "low" } ] },
      incoming: { total_pieces: 300, overdue_promise_orders: 2, overdue_promise_pieces: 140, due_today_orders: 0, no_promise_orders: 1,
        orders: [{ id: "o1", supplier_name: "مصنع السلام", number: "PO-4", expected_at: "2026-12-20", received_pieces: 120, pieces: 300, total: "450000", status: "partial" }] },
      timeline: [{ at: "2026-12-25T15:12:00Z", kind: "sale", label: "فاتورة 1042", amount: "2400" }],
    });
    if (p === "/orders/stages") return send({ stages: { confirm: 3, pick: 2, ship: 1, cod: 4, problem: 1, all: 40 },
      cod_awaiting_settlement: "4500.00", cod_awaiting_settlement_by_currency: { EGP: "4500.00" } });
    if (p === "/orders") return send({ items: [{
      id: "11111111-1111-1111-1111-111111111111", number: "ORD-100", customer_id: null,
      customer_name: "أم يوسف عبد الرحمن", customer_phone: "01001234567", conversation_id: null,
      channel: "whatsapp", fulfillment_type: "delivery", status: "pending", version: 1,
      grand_total: "1250.00", currency: "EGP", net_collected: "0.00", received_in_shop: "0.00",
      refund_due: "0.00", remaining: "1250.00", cod_awaiting_settlement: "0.00",
      items_count: 2, pieces_count: 3,
      items_summary: [{ title: "عباية سودا مطرزة", sku: "AB-1", quantity: 2, size: "L", color: "أسود" },
                      { title: "طرحة شيفون", sku: "SC-9", quantity: 1, size: null, color: "بيج" }],
      city: "مدينة نصر", governorate: "القاهرة", created_at: new Date(Date.now() - 5 * 3600e3).toISOString(),
    }], next_cursor: null });
    if (p === "/customers") return send({ items: [
      { id: "c1", name: "سارة محمود", phone: "01001234567", lifetime_value: "5200", is_blocked: false, is_archived: false,
        created_at: "2026-11-01T00:00:00Z", sizes: ["M", "L"], colors: ["أسود", "بيج"], channels: ["whatsapp"],
        last_purchase_at: "2026-12-24T10:00:00Z", orders_count: 6, tags: [] },
      { id: "c2", name: "عميل جديد لسه ما اشتراش", phone: "01007654321", lifetime_value: "0", is_blocked: false, is_archived: false,
        created_at: "2026-12-25T00:00:00Z", sizes: [], colors: [], channels: [],
        last_purchase_at: null, orders_count: 0, tags: [] },
    ], next_cursor: null, summary: { total: 2, active: 2, blocked: 0, vip: 1, has_phone: 2,
      total_lifetime_value: "5200", average_lifetime_value: "2600", vip_threshold: "1000",
      archived: 0, loyal: 1, at_risk: 0, lapsed: 0 } });
    if (p === "/ai/usage/summary") return send({ days: 24, totals: { cost: "0.86", tokens_in: 1641696, tokens_out: 18034 } });
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });
}

test("homepage orders work strip, paid invoices, broken promise", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("homepage-orders-work")).toBeVisible();
  await expect(page.getByTestId("homepage-orders-work")).toContainText("بانتظار التأكيد");
  await page.getByTestId("homepage-incoming-broken-promise").scrollIntoViewIfNeeded();
  await expect(page.getByTestId("homepage-incoming-broken-promise")).toBeVisible();
  await shot(page, "homepage");
});

test("orders confirm row shows items size/colour and WhatsApp action", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/orders?stage=confirm", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("order-row-items-ORD-100")).toContainText("أسود / L");
  await expect(page.getByTestId("order-row-whatsapp-ORD-100")).toBeVisible();
  await shot(page, "orders-confirm");
});

test("customers segment basis and honest no-purchase badge", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("لسه ما اشتراش", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: /منتظم/ }).first().click();
  await expect(page.getByTestId("customers-segment-basis")).toContainText("3 طلبات");
  await shot(page, "customers");
});
