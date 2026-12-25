import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Orders money P1 (batch C): courier-held COD is its own term in the
 * equation (not "paid"), the queue states remaining/awaiting and the
 * server COD total, a cancelled paid order shows its refund due, and a
 * worker without pii:read still gets city + conversation path.
 */
const SHOTS = process.env.ORDERS_MONEY_SCREENS;
const A = "11111111-1111-1111-1111-111111111111";
const B = "22222222-2222-2222-2222-222222222222";

function order(patch = {}) {
  return {
    id: A,
    number: "ORD-20261225-100",
    customer_id: null,
    customer_name: "أم يوسف عبد الرحمن",
    customer_phone: "0100 123 4567",
    conversation_id: "55555555-5555-5555-5555-555555555555",
    channel: "whatsapp",
    fulfillment_type: "delivery",
    pickup_point_name: null,
    status: "delivered",
    version: 3,
    grand_total: "1250.00",
    subtotal: "1200.00",
    discount_total: "0.00",
    shipping_total: "50.00",
    tax_total: "0.00",
    currency: "EGP",
    net_collected: "1250.00",
    received_in_shop: "0.00",
    refund_due: "0.00",
    remaining: "0.00",
    overpaid: "0.00",
    cod_awaiting_settlement: "1250.00",
    cod_settled: "0.00",
    cod_refunded: "0.00",
    refunded_total: "0.00",
    items_count: 2,
    pieces_count: 3,
    items_summary: [{ title: "عباية سودا مطرزة · أسود · L", sku: "AB-BLK-L", quantity: 2 }],
    city: "مدينة نصر",
    governorate: "القاهرة",
    shipping_address: { city: "مدينة نصر", governorate: "القاهرة", address: "12 شارع مصطفى النحاس" },
    shipping_address_redacted: false,
    shipping_city: "مدينة نصر",
    shipping_governorate: "القاهرة",
    shipping_method: null,
    created_at: "2026-12-24T10:00:00Z",
    items: [
      { id: "i1", title: "عباية سودا مطرزة · أسود · L", sku: "AB-BLK-L", quantity: 2, unit_price: "450.00", total: "900.00" },
      { id: "i2", title: "طرحة شيفون · بيج", sku: "SC-BGE", quantity: 1, unit_price: "300.00", total: "300.00" },
    ],
    ...patch,
  };
}

const codPayment = {
  id: "p1", order_id: A, method: "cod", status: "authorized",
  amount: "1250.00", currency: "EGP", provider_ref: "مندوب أحمد",
  refunded: "0.00", paid_at: null, created_at: "2026-12-25T09:00:00Z",
};

async function mock(page, { permissions, rows, detail, payments }) {
  await page.context().addCookies([
    { name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" },
  ]);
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
    if (p === "/roles/me") return send({ role_code: "owner", permissions });
    if (p === "/orders/stages")
      return send({
        stages: { confirm: 1, pick: 0, ship: 0, cod: 1, problem: 1, all: 3 },
        cod_awaiting_settlement: "1250.00",
        cod_awaiting_settlement_by_currency: { EGP: "1250.00" },
      });
    if (p === "/orders") return send({ items: rows, next_cursor: null });
    if (p === `/orders/${A}` || p === `/orders/${B}`) return send(detail);
    if (p.endsWith("/payments")) return send(payments);
    if (p.endsWith("/shipments")) return send([]);
    if (p.endsWith("/status-history")) return send([]);
    if (p.includes("/realtime/"))
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

const OWNER = ["orders:read", "orders:write", "orders:money", "pii:read", "settings:read"];

test("COD queue and detail split courier-held cash from shop money", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 852 });
  const row = order();
  await mock(page, { permissions: OWNER, rows: [row], detail: row, payments: [codPayment] });
  await page.goto("/orders?stage=cod", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("orders-cod-awaiting-total")).toBeVisible();
  await expect(page.getByTestId("order-row-ORD-20261225-100")).toContainText("مع المندوب");
  await shot(page, "cod-queue-1920x852");
  await page.getByTestId("order-row-ORD-20261225-100").click();
  const eq = page.getByTestId("orders-money-equation");
  await expect(eq).toContainText("وصل المحل");
  await expect(eq).toContainText("مع المندوب لسه ما اتورّدش");
  await shot(page, "cod-detail-top-1920x852");
  const scroller = page.getByTestId("orders-detail-scroll");
  await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight; });
  await page.waitForTimeout(200);
  await expect(page.getByRole("button", { name: "تسجيل التسوية" })).toBeVisible();
  await shot(page, "cod-detail-bottom-1920x852");
});

test("cancelled paid order shows refund due in problems and detail", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 852 });
  const row = order({
    status: "cancelled", cod_awaiting_settlement: "0.00",
    received_in_shop: "1250.00", refund_due: "1250.00",
  });
  const payment = { ...codPayment, method: "card", status: "captured", provider_ref: null };
  await mock(page, { permissions: OWNER, rows: [row], detail: row, payments: [payment] });
  await page.goto("/orders?stage=problem", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("order-row-ORD-20261225-100")).toContainText("استرداد مستحق");
  await shot(page, "problem-queue-1920x852");
  await page.getByTestId("order-row-ORD-20261225-100").click();
  await expect(page.getByText(/استرداد مستحق للعميل/)).toBeVisible();
  await expect(page.getByRole("button", { name: "استرداد", exact: true })).toBeVisible();
  const scroller = page.getByTestId("orders-detail-scroll");
  await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight; });
  await page.waitForTimeout(200);
  await shot(page, "cancelled-refund-detail-bottom-1920x852");
});

test("worker without pii gets city and conversation, no phone or street", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 852 });
  const row = order({
    status: "pending", customer_phone: null, shipping_address: null,
    shipping_address_redacted: true, net_collected: "0.00",
    cod_awaiting_settlement: "0.00", remaining: "1250.00",
  });
  await mock(page, {
    permissions: ["orders:read", "orders:write", "settings:read"],
    rows: [row], detail: row, payments: [],
  });
  await page.goto("/orders?stage=confirm", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("orders-queue-hint")).toContainText("أكّد من محادثة العميل");
  await shot(page, "confirm-queue-no-pii-1920x852");
  await page.getByTestId("order-row-ORD-20261225-100").click();
  await expect(page.getByText(/التوصيل إلى/)).toBeVisible();
  await expect(page.getByRole("button", { name: "تأكيد الطلب" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("12 شارع مصطفى النحاس");
  const scroller = page.getByTestId("orders-detail-scroll");
  await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight; });
  await page.waitForTimeout(200);
  await shot(page, "confirm-detail-no-pii-bottom-1920x852");
});
