import { expect, test } from "@playwright/test";

// Geometry guards from the 2026-12-25 real-WhatsApp comparison:
// attach menu anchored to its button, filters one row, large emoji
// panel, contact panel at the chat edge. Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();

async function boot(page) {
  const row = { id: "c1", channel: "whatsapp", status: "open", customer_id: "cust-1", customer_name: "Sara Ahmed Long Name", customer_phone: "201001234567", unread_count: 2, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "hi", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false };
  const messages = [
    { id: "m1", direction: "inbound", body: "السلام عليكم، هل الهودي الأسود مقاس L متاح؟ وعايزة أعرف سعر التوصيل للقاهرة وبياخد كام يوم عشان أظبط ميعاد الاستلام", created_at: now(), status: "received", content_type: "text" },
    { id: "m2", direction: "outbound", body: "وعليكم السلام، أيوه متاح. تحبي أحجزهولك؟", created_at: now(), status: "read", content_type: "text" },
  ];
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const send = (data, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (url.pathname === "/api/v1/auth/me") return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (url.pathname === "/api/v1/channels/status") return send([{ channel: "whatsapp", connected: true }]);
    if (url.pathname === "/api/v1/inbox") return send({ items: url.searchParams.get("archived") === "true" ? [] : [row], next_cursor: null, counts: { total: 1, waiting: 1, approvals: 0, mine: 0, unassigned: 1 } });
    if (url.pathname === "/api/v1/conversations/c1/messages" && route.request().method() === "GET") return send({ items: messages, next_cursor: null });
    return send({ items: [], next_cursor: null });
  });
  await page.goto("/inbox?channel=whatsapp", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("composer-input")).toBeVisible();
}

test("attach menu opens anchored to the + button; filters all visible wrapped", async ({ page }) => {
  await boot(page);
  const filters = await page.getByTestId("chat-filters").boundingBox();
  expect(filters.height).toBeLessThan(120); // wrapped: live test showed one row clips 3 of 6
  await page.getByTestId("composer-attach").click();
  const menu = page.getByTestId("attach-menu");
  await expect(menu).toBeVisible();
  const menuBox = await menu.boundingBox();
  const btnBox = await page.getByTestId("composer-attach").boundingBox();
  expect(Math.abs(menuBox.x - btnBox.x)).toBeLessThan(24);
  expect(menuBox.width).toBeLessThanOrEqual(264);
  await page.screenshot({ path: "../whatsapp-live-defects-shots/attach-anchored-1920x852.png" });
});

test("emoji panel is compact with GIF/sticker tabs; contact panel at edge", async ({ page }) => {
  await boot(page);
  await page.getByTestId("composer-emoji").click();
  const panel = page.getByTestId("emoji-panel");
  await expect(panel).toBeVisible();
  const box = await panel.boundingBox();
  expect(box.width).toBeLessThanOrEqual(580);
  expect(box.height).toBeLessThanOrEqual(440);
  await expect(page.getByTestId("emoji-tab-gif")).toBeVisible();
  await expect(page.getByTestId("emoji-tab-stickers")).toBeVisible();
  await page.screenshot({ path: "../whatsapp-live-defects-shots/emoji-panel-1920x852.png" });
  await page.keyboard.press("Escape");
  await page.getByTestId("header-identity").click();
  const info = page.getByTestId("contact-info");
  await expect(info).toBeVisible();
  const infoBox = await info.boundingBox();
  expect(infoBox.x + infoBox.width).toBeGreaterThan(1700);
  await page.screenshot({ path: "../whatsapp-live-defects-shots/contact-edge-1920x852.png" });
});
