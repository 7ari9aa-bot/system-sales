import { expect, test } from "@playwright/test";

// Right-click like real WhatsApp: on a message the reaction pill + action
// menu open at the cursor; on a chat row the chat menu opens at the cursor.
// Both stay inside the viewport. Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();

async function boot(page) {
  const row = { id: "c1", channel: "whatsapp", status: "open", customer_id: "cust-1", customer_name: "Sara Ahmed", customer_phone: "201001234567", unread_count: 2, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "hi", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false };
  const messages = [
    { id: "m1", direction: "inbound", body: "السلام عليكم، هل الهودي الأسود مقاس L متاح؟", created_at: now(), status: "received", content_type: "text" },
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

test("right-click a message: reactions + menu at the cursor, inside the viewport", async ({ page }) => {
  await boot(page);
  const bubble = page.getByTestId("whatsapp-bubble").first();
  const box = await bubble.boundingBox();
  await bubble.click({ button: "right", position: { x: 40, y: 12 } });
  const menu = page.getByTestId("message-menu");
  await expect(menu).toBeVisible();
  await expect(page.getByTestId("quick-reaction")).toHaveCount(6);
  await expect(page.getByTestId("menu-reply")).toBeVisible();
  await expect(page.getByTestId("menu-copy")).toBeVisible();
  const menuBox = await menu.boundingBox();
  expect(Math.abs(menuBox.x - (box.x + 40))).toBeLessThan(8);
  expect(menuBox.x + menuBox.width).toBeLessThanOrEqual(1920);
  expect(menuBox.y + menuBox.height).toBeLessThanOrEqual(852);
  await page.screenshot({ path: "../../right-click-shots/message-right-click-1920x852.png" });
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
});

test("right-click a chat row: chat menu at the cursor", async ({ page }) => {
  await boot(page);
  const row = page.getByTestId("chat-row").first();
  const box = await row.boundingBox();
  await row.click({ button: "right", position: { x: 60, y: 20 } });
  const menu = page.getByTestId("chat-list-menu");
  await expect(menu).toBeVisible();
  for (const id of ["act-archive", "act-mute", "act-pin", "act-unread"]) {
    await expect(page.getByTestId(id)).toBeVisible();
  }
  const menuBox = await menu.boundingBox();
  expect(Math.abs(menuBox.x - (box.x + 60))).toBeLessThan(8);
  expect(menuBox.x + menuBox.width).toBeLessThanOrEqual(1920);
  expect(menuBox.y + menuBox.height).toBeLessThanOrEqual(852);
  await page.screenshot({ path: "../../right-click-shots/row-right-click-1920x852.png" });
});
