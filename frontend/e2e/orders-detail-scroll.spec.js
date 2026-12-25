import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Orders detail scroll (HAMED live, 2026-12-25): the shell is
 * exactly viewport-height with overflow hidden and the queue is a
 * no-scroll command page, so the long order detail must scroll
 * inside its own region. Before the fix everything below the fold
 * (money, history) was clipped with no way to reach it.
 */
const SHOTS = process.env.ORDERS_SCROLL_SCREENS;
const ORDER_ID = "11111111-1111-1111-1111-111111111111";

const order = {
  id: ORDER_ID,
  number: "ORD-20261208-92146D",
  customer_id: null,
  customer_name: "زبون نقدي",
  customer_phone: null,
  conversation_id: null,
  channel: "pos",
  fulfillment_type: "counter",
  pickup_point_name: null,
  status: "confirmed",
  version: 1,
  grand_total: "5400.00",
  subtotal: "5400.00",
  discount_total: "0.00",
  shipping_total: "0.00",
  tax_total: "0.00",
  currency: "EGP",
  net_collected: "5400.00",
  remaining: "0.00",
  overpaid: "0.00",
  cod_awaiting_settlement: "0.00",
  cod_settled: "0.00",
  cod_refunded: "0.00",
  items_count: 12,
  pieces_count: 12,
  items_summary: [{ title: "قميص كتان أبيض", sku: "SKU-0002-0101", quantity: 1 }],
  city: null,
  governorate: null,
  shipping_address: null,
  shipping_address_redacted: false,
  shipping_method: null,
  created_at: "2026-12-08T19:30:00Z",
  items: Array.from({ length: 12 }, (_, i) => ({
    id: `item-${i + 1}`,
    title: `قميص كتان أبيض ${i + 1}`,
    sku: `SKU-0002-01${String(i + 1).padStart(2, "0")}`,
    quantity: 1,
    unit_price: "450.00",
    total: "450.00",
  })),
};

async function mock(page) {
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
        id: "u1",
        email: "o@shop.com",
        full_name: "حامد",
        is_platform_admin: false,
        apps: [
          {
            id: "app1",
            workspace_id: "app1",
            tenant_id: "t1",
            name: "المحل",
            vertical: "apparel",
            role_code: "owner",
          },
        ],
        tenants: [
          {
            id: "t1",
            name: "المحل",
            slug: "shop",
            role_code: "owner",
            vertical: "apparel",
          },
        ],
      });
    if (p === "/roles/me")
      return send({
        role_code: "owner",
        permissions: ["orders:read", "orders:write", "settings:read"],
      });
    if (p === "/orders/stages")
      return send({
        stages: { confirm: 0, pick: 0, ship: 0, cod: 0, problem: 0, all: 1 },
        cod_awaiting_settlement: "0",
      });
    if (p === "/orders") return send({ items: [order], next_cursor: null });
    if (p === `/orders/${ORDER_ID}`) return send(order);
    if (p === `/orders/${ORDER_ID}/payments`) return send([]);
    if (p === `/orders/${ORDER_ID}/shipments`) return send([]);
    if (p === `/orders/${ORDER_ID}/status-history`) return send([]);
    if (p.includes("/realtime/"))
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: 'data: {"error":"e2e"}\n\n',
      });
    return send({});
  });
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

test("order detail scrolls to its bottom inside the fixed shell", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 852 });
  await mock(page);
  await page.goto(`/orders?stage=all&order=${ORDER_ID}`, {
    waitUntil: "domcontentloaded",
  });

  const scroller = page.getByTestId("orders-detail-scroll");
  await expect(scroller).toBeVisible();
  await expect(page.getByText("القطع", { exact: true })).toBeVisible();
  await shot(page, "orders-detail-top-1920x852");
  // Detail spans the content width, no narrow centred column.
  const widths = await page.evaluate(() => {
    const scroller = document.querySelector('[data-testid="orders-detail-scroll"]');
    const wide = document.querySelector('[data-testid="orders-detail-wide"]');
    return { scroller: scroller.clientWidth, wide: wide.getBoundingClientRect().width };
  });
  expect(widths.wide).toBeGreaterThan(widths.scroller - 80);

  const before = await scroller.evaluate((el) => ({
    clientHeight: el.clientHeight,
    scrollHeight: el.scrollHeight,
    overflowY: getComputedStyle(el).overflowY,
    docScrolls:
      document.scrollingElement.scrollHeight >
      document.scrollingElement.clientHeight + 1,
  }));
  // The detail is taller than the viewport and the region — not
  // the document — is what scrolls.
  expect(before.overflowY).toBe("auto");
  expect(before.scrollHeight).toBeGreaterThan(before.clientHeight);
  expect(before.docScrolls).toBe(false);

  // Scroll to the very bottom: the last money row must land fully
  // inside the viewport, nothing eaten by the shell edge.
  await scroller.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await page.waitForTimeout(150);
  const bottom = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="orders-detail-scroll"]');
    const last = el.querySelector("section:last-of-type") || el.lastElementChild;
    const box = last.getBoundingClientRect();
    return {
      scrollTop: el.scrollTop,
      maxScroll: el.scrollHeight - el.clientHeight,
      lastBottom: box.bottom,
      viewport: window.innerHeight,
      lastText: last.textContent.slice(0, 80),
    };
  });
  expect(bottom.scrollTop).toBeGreaterThanOrEqual(bottom.maxScroll - 1);
  expect(bottom.lastBottom).toBeLessThanOrEqual(bottom.viewport);
  await expect(page.getByText("الفلوس", { exact: true })).toBeVisible();
  await shot(page, "orders-detail-bottom-1920x852");
});
