import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Orders items 14-17 detail states: confirm gates with deposit
 * shortfall, saved picking + waybill ship form, failed-shipment
 * problem panel (retry / return-to-shop refusal fee), refusal fee due,
 * and partial return / exchange with returns history.
 */
const SHOTS = process.env.ORDERS_14_17_SCREENS;
const A = "11111111-1111-1111-1111-111111111111";

function order(patch = {}) {
  return {
    id: A,
    number: "ORD-20261225-140",
    customer_id: null,
    customer_name: "أم يوسف عبد الرحمن",
    customer_phone: "0100 123 4567",
    conversation_id: "55555555-5555-5555-5555-555555555555",
    channel: "whatsapp",
    fulfillment_type: "delivery",
    pickup_point_name: null,
    status: "pending",
    version: 3,
    grand_total: "950.00",
    subtotal: "900.00",
    discount_total: "0.00",
    shipping_total: "50.00",
    tax_total: "0.00",
    currency: "EGP",
    net_collected: "0.00",
    received_in_shop: "0.00",
    refund_due: "0.00",
    remaining: "950.00",
    overpaid: "0.00",
    cod_awaiting_settlement: "0.00",
    cod_settled: "0.00",
    cod_refunded: "0.00",
    refunded_total: "0.00",
    items_count: 1,
    pieces_count: 2,
    items_summary: [{ title: "عباية سودا مطرزة · أسود · L", sku: "AB-BLK-L", quantity: 2 }],
    city: "مدينة نصر",
    governorate: "القاهرة",
    shipping_address: { city: "مدينة نصر", governorate: "القاهرة", address: "12 شارع مصطفى النحاس" },
    shipping_address_redacted: false,
    shipping_city: "مدينة نصر",
    shipping_governorate: "القاهرة",
    shipping_method: null,
    created_at: "2026-12-25T10:00:00Z",
    gate_blockers: [],
    deposit: null,
    returns: [],
    refusal_fee: null,
    items: [
      {
        id: "i1",
        product_id: "prod-1",
        title: "عباية سودا مطرزة · أسود · L",
        sku: "AB-BLK-L",
        quantity: 2,
        unit_price: "450.00",
        total: "900.00",
        picked_quantity: 0,
        returned_quantity: 0,
      },
    ],
    ...patch,
  };
}

async function mock(page, { detail, payments = [], shipments = [] }) {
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
    if (p === "/roles/me")
      return send({
        role_code: "owner",
        permissions: ["orders:read", "orders:write", "orders:money", "pii:read", "settings:read"],
      });
    if (p === "/orders/stages")
      return send({
        stages: { confirm: 1, pick: 1, ship: 1, cod: 0, problem: 1, all: 4 },
        cod_awaiting_settlement: "0.00",
        cod_awaiting_settlement_by_currency: {},
      });
    if (p === "/orders") return send({ items: [detail], next_cursor: null });
    if (p === `/orders/${A}`) return send(detail);
    if (p.endsWith("/payments")) return send(payments);
    if (p.endsWith("/shipments")) return send(shipments);
    if (p.endsWith("/status-history")) return send([]);
    if (p === "/products/prod-1/variants")
      return send([
        { id: "var-xl", size: "XL", color: "أسود", price: "500.00" },
        { id: "var-l", size: "L", color: "أسود", price: "450.00" },
      ]);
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

async function openDetail(page, stage) {
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.goto(`/orders?stage=${stage}&order=${A}`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("orders-detail-wide")).toBeVisible();
}

test("confirm gate: deposit shortfall stated, confirm locked", async ({ page }) => {
  test.setTimeout(120_000);
  await mock(page, {
    detail: order({
      status: "pending",
      gate_blockers: ["deposit"],
      deposit: { required: "200.00", collected: "0.00", shortfall: "200.00", satisfied: false },
    }),
  });
  await openDetail(page, "confirm");
  await expect(page.getByText(/قبل التأكيد لازم/)).toBeVisible();
  await expect(page.getByRole("button", { name: "تأكيد الطلب" })).toBeDisabled();
  await shot(page, "confirm-deposit-gate-1920x852");
});

test("ship gate: saved picking and required waybill", async ({ page }) => {
  test.setTimeout(120_000);
  await mock(page, {
    detail: order({
      status: "processing",
      gate_blockers: [],
      items: [
        {
          id: "i1", product_id: "prod-1", title: "عباية سودا مطرزة · أسود · L",
          sku: "AB-BLK-L", quantity: 2, unit_price: "450.00", total: "900.00",
          picked_quantity: 2, returned_quantity: 0,
        },
      ],
    }),
  });
  await openDetail(page, "ship");
  await expect(page.getByText(/بيتحفظ وبيقفل الشحن/)).toBeVisible();
  await expect(page.getByRole("button", { name: "تسجيل الشحنة" })).toBeDisabled();
  await page.getByLabel(/شركة الشحن أو المندوب/).fill("مندوب المتجر");
  await page.getByLabel(/رقم التتبع أو البوليصة/).fill("WB-140");
  await expect(page.getByRole("button", { name: "تسجيل الشحنة" })).toBeEnabled();
  await page.locator("#order-shipment-form").scrollIntoViewIfNeeded();
  await shot(page, "ship-waybill-picking-1920x852");
});

test("failed shipment: retry and return-to-shop refusal fee panel", async ({ page }) => {
  test.setTimeout(120_000);
  await mock(page, {
    detail: order({ status: "shipped" }),
    shipments: [
      {
        id: "s1", order_id: A, carrier: "مندوب المتجر", tracking_number: "WB-140",
        status: "failed", failure_reason: "address_wrong", parent_shipment_id: null,
        shipped_at: "2026-12-25T11:00:00Z", delivered_at: null, label_url: null,
      },
    ],
  });
  await openDetail(page, "problem");
  await expect(page.getByText("مشكلة في التسليم")).toBeVisible();
  await expect(page.getByRole("button", { name: "إعادة محاولة التسليم" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "عودة الطرد للمحل وإقفال الطلب" }),
  ).toBeVisible();
  await page.locator("#order-shipment-problem").scrollIntoViewIfNeeded();
  await shot(page, "shipment-problem-retry-fee-1920x852");
});

test("refusal fee due: collect or waive", async ({ page }) => {
  test.setTimeout(120_000);
  await mock(page, {
    detail: order({
      status: "returned",
      refusal_fee: { amount: "60.00", collected: "0.00", due: "60.00", status: "due" },
    }),
  });
  await openDetail(page, "problem");
  await expect(page.getByText("رسوم رفض مستحقة")).toBeVisible();
  await expect(page.getByRole("button", { name: "إعفاء من الرسوم" })).toBeVisible();
  await shot(page, "refusal-fee-due-1920x852");
});

test("partial return / exchange panel with returns history, bottom reachable", async ({ page }) => {
  test.setTimeout(120_000);
  await mock(page, {
    detail: order({
      status: "completed",
      net_collected: "950.00",
      received_in_shop: "950.00",
      remaining: "0.00",
      refund_due: "450.00",
      returns: [
        {
          kind: "partial_return", returned_amount: "450.00", refund_due: "450.00",
          idempotency_key: "shot-1",
        },
      ],
      items: [
        {
          id: "i1", product_id: "prod-1", title: "عباية سودا مطرزة · أسود · L",
          sku: "AB-BLK-L", quantity: 2, unit_price: "450.00", total: "900.00",
          picked_quantity: 2, returned_quantity: 1,
        },
      ],
    }),
    payments: [
      {
        id: "p1", order_id: A, method: "cash", status: "captured", amount: "950.00",
        currency: "EGP", provider_ref: null, refunded: "0.00",
        paid_at: "2026-12-25T09:00:00Z", created_at: "2026-12-25T09:00:00Z",
      },
    ],
  });
  await openDetail(page, "all");
  await expect(page.getByText("مرتجعات واستبدالات")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "مرتجع جزئي / استبدال مقاس أو لون" }),
  ).toBeVisible();
  await page.getByLabel("عدد الراجع").fill("1");
  await page.getByRole("radio", { name: "استبدال" }).click();
  await page.getByLabel("المقاس/اللون البديل").focus();
  await expect(page.getByRole("option", { name: /XL/ })).toBeAttached();
  const scroller = page.getByTestId("orders-detail-scroll");
  await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await shot(page, "partial-return-exchange-bottom-1920x852");
});
