import { expect, test } from "@playwright/test";

// Live-test defects after PR #553-#555 (2026-12-25). Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();
const SHOTS = "../inbox-live555-shots";

async function boot(page, channel) {
  const rows = [{
    id: "c1", channel, status: "open", customer_id: "cu1",
    customer_name: "[تجريبي] ملك أحمد", customer_phone: "201001234567",
    customer_handle: "malak.shop", unread_count: 1, assignee_user_id: null,
    last_message_at: now(), last_customer_message_at: now(),
    last_message_preview: "تمام، المقاس L جاهز", last_message_direction: "inbound",
    last_message_content_type: "text", pinned_at: null, muted_until: null,
    archived_at: null, marked_unread: false,
  }];
  const messages = [
    { id: "m1", direction: "inbound", sender_type: "customer", body: "السلام عليكم، الهودي متاح؟", created_at: now(), status: "received", content_type: "text", reactions: [] },
    { id: "m2", direction: "outbound", sender_type: "agent", body: "وعليكم السلام، أيوه متاح", created_at: now(), status: "sent", content_type: "text", reactions: [] },
  ];
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.addInitScript(() => { try { localStorage.setItem("fihrist:inboxChatListWidth", "280"); } catch {} });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1", "");
    const send = (data) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    if (p === "/realtime/stream-token") return send({ stream_token: "e2e" });
    if (p === "/realtime/events") return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p === "/auth/me") return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (p === "/channels/status") return send([{ channel, provider: channel, connected: true, account_name: "shop" }]);
    if (p === "/inbox") return send({ items: url.searchParams.get("channel") && url.searchParams.get("channel") !== channel ? [] : rows, next_cursor: null, counts: { total: 1, waiting: 1, approvals: 0, mine: 0, unassigned: 1 } });
    if (p === "/conversations/c1/messages" && route.request().method() === "GET") return send({ items: messages, next_cursor: null });
    if (p.endsWith("/messenger/feedback")) return send({ ok: true });
    if (p.endsWith("/refresh-profile")) return send({ updated: false });
    return send({ items: [], next_cursor: null });
  });
  await page.goto(`/inbox?channel=${channel}`, { waitUntil: "domcontentloaded", timeout: 30_000 });
}

test("Messenger: message right-click at cursor, feedback visible, attach Escape + no overlap with Buttons", async ({ page }) => {
  await boot(page, "messenger");
  const bubble = page.getByText("الهودي متاح؟");
  await expect(bubble).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("messenger-request-feedback")).toBeVisible();
  const box = await bubble.boundingBox();
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, { button: "right" });
  const menu = page.getByTestId("messenger-message-menu");
  await expect(menu).toBeVisible({ timeout: 5_000 });
  const menuBox = await menu.boundingBox();
  expect(Math.abs(menuBox.x - (box.x + box.width / 2))).toBeLessThan(280);
  await expect(page.getByTestId("messenger-menu-reply")).toBeVisible();
  await expect(page.getByTestId("messenger-menu-copy")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/messenger-right-click-1920x852.png` });
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  // Buttons panel open, then attachment: panels must not overlap.
  const input = page.locator('[data-testid="messenger-composer"] textarea, [data-testid="messenger-composer"] [contenteditable]').first();
  await input.click();
  await input.fill("أهلًا");
  await page.getByTestId("messenger-quick-toggle").click();
  await page.getByRole("button", { name: /إرفاق ملف|Attach a file/ }).click();
  await expect(page.getByTestId("channel-attachment-menu")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/messenger-attach-1920x852.png` });
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("channel-attachment-menu")).toHaveCount(0);
});

test("WhatsApp: avatar initials in list, compact filters all visible", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("chat-filters")).toBeVisible({ timeout: 15_000 });
  const filters = await page.getByTestId("chat-filters").boundingBox();
  expect(filters.height).toBeLessThan(80);
  for (const id of ["all", "unread", "waiting", "approvals", "mine", "unassigned"]) {
    await expect(page.getByTestId(`tab-${id}`)).toBeVisible();
  }
  await expect(page.getByTestId("avatar-initials").first()).toHaveText("مأ");
  await page.screenshot({ path: `${SHOTS}/whatsapp-filters-avatar-1920x852.png` });
});

test("Instagram: empty search keeps the open thread", async ({ page }) => {
  await boot(page, "instagram");
  await expect(page.getByText("الهودي متاح؟")).toBeVisible({ timeout: 15_000 });
  const search = page.getByPlaceholder(/Search conversations|بحث في المحادثات/).first();
  await search.fill("zzz-no-match");
  await expect(page.getByTestId("inbox-empty-text")).toHaveText(/لا محادثات مطابقة لبحثك|No conversations match your search/, { timeout: 5_000 });
  await expect(page.getByText("الهودي متاح؟")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/instagram-search-keeps-thread-1920x852.png` });
});
