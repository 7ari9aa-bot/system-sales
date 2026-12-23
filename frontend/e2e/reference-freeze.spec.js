import { expect, test } from "@playwright/test";

/**
 * Reference freeze, visual half (frontend mission phase 0, 2026-12-23).
 * Inbox/channels + cashier are the polished reference and must not be
 * restyled while other pages are reworked. These screenshots are the
 * baseline, published with the playwright-test-results artifact on
 * every CI run; the hard gate is the file-hash half
 * (scripts/reference-freeze.mjs) plus the geometry assertions below.
 * Committed pixel snapshots still need a local Chromium to generate
 * (install approval pending 2026-12-23); until then screenshots are
 * evidence, not a diff gate — stated plainly, not faked.
 * Mocks mirror inbox-whatsapp-fidelity.spec.js / cashier-smoke.spec.js
 * with fixed timestamps so pixels are stable.
 */
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const FIXED = "2026-12-23T08:00:00.000Z";
async function shot(page, testInfo, name) {
  await page.screenshot({ path: testInfo.outputPath(name), animations: "disabled" });
}

async function bootInbox(page, theme, size) {
  await page.setViewportSize(size);
  const row = {
    id: "c1", channel: "whatsapp", status: "open", customer_id: "cu1",
    customer_name: "Sara", customer_phone: "201001234560", unread_count: 0,
    last_message_at: FIXED, last_customer_message_at: FIXED,
    last_message_preview: "مرحبا", last_message_content_type: "text",
    pinned_at: null, muted_until: null, archived_at: null, marked_unread: false,
  };
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.addInitScript((t) => localStorage.setItem("salesos.theme", t), theme);
  await page.route("**/api/v1/**", async (route) => {
    const u = new URL(route.request().url());
    const send = (d) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(d) });
    if (u.pathname === "/api/v1/auth/me") return send({ id: "u", email: "m@e.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (u.pathname === "/api/v1/channels/status") return send([{ provider: "whatsapp", connected: true, enabled_for_me: true, locked: false, lifecycle: "connected", webhook_status: "active", account_name: "Shop" }]);
    if (u.pathname === "/api/v1/inbox") return send({ items: [row], next_cursor: null });
    if (u.pathname.endsWith("/messages")) return send({ items: [{ id: "m1", direction: "inbound", body: "مرحبا", content_type: "text", status: "received", created_at: FIXED, reactions: [] }], next_cursor: null });
    return send({ items: [], next_cursor: null });
  });
  await page.goto("/inbox", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("chat-list")).toBeVisible();
  await page.getByText("Sara").first().click();
  await expect(page.getByTestId("chat-header")).toBeVisible();
  await page.waitForTimeout(400);
}

async function bootCashier(page, routePath, size) {
  await page.setViewportSize(size);
  await page.context().addCookies([{ name: "csrf_token", value: "test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", (route) => {
    const url = route.request().url();
    if (url.includes("/realtime/stream-token")) return route.fulfill({ json: { stream_token: "e2e" } });
    if (url.includes("/realtime/events")) {
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    }
    if (url.includes("/auth/me")) {
      return route.fulfill({ json: { id: "u1", email: "t@example.com", full_name: "Tester", role: "owner" } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto(routePath, { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.locator(".cashier-root")).toBeVisible({ timeout: 8000 });
  await expect(page.getByTestId("cashier-page-loading")).toHaveCount(0, { timeout: 15_000 });
  await page.waitForTimeout(400);
}

test("reference: inbox whatsapp light desktop", async ({ page }, testInfo) => {
  await bootInbox(page, "light", { width: 1280, height: 780 });
  const header = await page.getByTestId("chat-header").boundingBox();
  const list = await page.getByTestId("chat-list").boundingBox();
  expect(Math.round(header.y)).toBe(0);
  expect(Math.round(list.y)).toBe(0);
  expect(Math.round(list.y + list.height)).toBe(780);
  await shot(page, testInfo, "inbox-whatsapp-light.png");
});

test("reference: inbox whatsapp dark desktop", async ({ page }, testInfo) => {
  await bootInbox(page, "dark", { width: 1280, height: 780 });
  await shot(page, testInfo, "inbox-whatsapp-dark.png");
});

test("reference: inbox whatsapp light mobile", async ({ page }, testInfo) => {
  await bootInbox(page, "light", { width: 390, height: 844 });
  await shot(page, testInfo, "inbox-whatsapp-mobile.png");
});

test("reference: cashier pos desktop", async ({ page }, testInfo) => {
  await bootCashier(page, "/cashier/pos", { width: 1280, height: 800 });
  await shot(page, testInfo, "cashier-pos.png");
});

test("reference: cashier returns desktop (exchange inherits this)", async ({ page }, testInfo) => {
  await bootCashier(page, "/cashier/returns", { width: 1280, height: 800 });
  await shot(page, testInfo, "cashier-returns.png");
});
