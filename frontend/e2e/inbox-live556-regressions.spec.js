import { expect, test } from "@playwright/test";

// Live retest after PR #556 + WhatsApp filters/new-chat (2026-12-25). Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();
const SHOTS = "../../inbox-live558-shots";

async function boot(page, channel, path, listWidth = 280) {
  const rows = [{
    id: "c1", channel, status: "open", customer_id: "cu1",
    customer_name: "[تجريبي] ملك أحمد", customer_phone: "201001234567",
    customer_handle: "malak.shop", unread_count: 12, assignee_user_id: null,
    last_message_at: now(), last_customer_message_at: now(),
    last_message_preview: "تمام، المقاس L جاهز", last_message_direction: "inbound",
    last_message_content_type: "text", pinned_at: null, muted_until: null,
    archived_at: null, marked_unread: false,
  }];
  const messages = [
    { id: "m1", direction: "inbound", sender_type: "customer", body: "السلام عليكم، الهودي متاح؟", created_at: now(), status: "received", content_type: "text", reactions: [] },
  ];
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.addInitScript((w) => { try { localStorage.setItem("fihrist:inboxChatListWidth", String(w)); localStorage.setItem("fihrist:inboxChatListWidth:u", String(w)); } catch {} }, listWidth);
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1", "");
    const send = (data, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (p === "/realtime/stream-token") return send({ stream_token: "e2e" });
    if (p === "/realtime/events") return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p === "/auth/me") return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (p === "/channels/status") return send([{ channel, provider: channel, connected: true, account_name: "shop" }]);
    if (p === "/inbox") return send({ items: url.searchParams.get("channel") && url.searchParams.get("channel") !== channel ? [] : rows, next_cursor: null, counts: { [channel]: { total: 8, unread: 12, unread_chats: 6, waiting: 6, approvals: 0, mine: 0, unassigned: 1 } } });
    if (p === "/conversations/start") return send({ conversation_id: "c1", customer_id: "cu1" }, 201);
    if (p === "/conversations/c1/messages" && route.request().method() === "GET") return send({ items: messages, next_cursor: null });
    if (p.endsWith("/refresh-profile")) return send({ updated: false });
    return send({ items: [], next_cursor: null });
  });
  await page.goto(path || `/inbox?channel=${channel}`, { waitUntil: "domcontentloaded", timeout: 30_000 });
}

// Playwright's toBeVisible() passes for a menu clipped by an overflow-hidden
// ancestor (the PR #558 live failure): it was in the DOM with a box, yet
// never painted. Assert the menu's centre is actually hit-testable.
async function expectMenuPainted(page) {
  const menu = page.getByTestId("tab-more-menu");
  await expect(menu).toBeVisible();
  await page.waitForTimeout(350); // menu-in motion settles
  const box = await menu.boundingBox();
  expect(box.height).toBeGreaterThan(80);
  const hit = await page.evaluate(({ x, y }) => {
    const el = document.elementFromPoint(x, y);
    return Boolean(el?.closest('[data-testid="tab-more-menu"]'));
  }, { x: box.x + box.width / 2, y: box.y + box.height / 2 });
  expect(hit).toBe(true);
  // Portalled to <body>, outside the overflow-hidden filter row.
  const parentIsBody = await menu.evaluate((el) => el.parentElement === document.body);
  expect(parentIsBody).toBe(true);
  return box;
}

test("WhatsApp: All/Unread + dropdown one row; + opens working new-chat", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("chat-filters")).toBeVisible({ timeout: 15_000 });
  const filters = await page.getByTestId("chat-filters").boundingBox();
  expect(filters.height).toBeLessThan(48);
  await expect(page.getByTestId("filter-count-all")).toHaveText("8");
  await expect(page.getByTestId("filter-count-unread")).toHaveText("6");
  await page.getByTestId("tab-more").click();
  await expectMenuPainted(page);
  await expect(page.getByTestId("tab-waiting")).toBeVisible();
  await expect(page.getByTestId("tab-approvals")).toBeVisible();
  await expect(page.getByTestId("filter-count-approvals")).toHaveText("0");
  await expect(page.getByTestId("filter-count-waiting")).toHaveText("6");
  await page.screenshot({ path: `${SHOTS}/whatsapp-filters-dropdown-1920x852.png` });
  await page.getByTestId("tab-waiting").click();
  await expect(page.getByTestId("tab-more")).toContainText(/بانتظار الرد|Waiting/);
  await page.getByTestId("new-chat").click();
  await expect(page.getByTestId("new-chat-panel")).toBeVisible();
  await page.getByTestId("new-chat-phone").fill("+201009876543");
  await page.screenshot({ path: `${SHOTS}/whatsapp-new-chat-1920x852.png` });
  await page.getByTestId("new-chat-start").click();
  await expect(page.getByTestId("new-chat-panel")).toHaveCount(0);
});

test("Messenger: attachment menu anchored beside its button", async ({ page }) => {
  await boot(page, "messenger");
  await expect(page.getByText("الهودي متاح؟")).toBeVisible({ timeout: 15_000 });
  const button = page.getByRole("button", { name: /إرفاق ملف|Attach a file/ });
  const btnBox = await button.boundingBox();
  await button.click();
  const menu = page.getByTestId("channel-attachment-menu");
  await expect(menu).toBeVisible();
  const menuBox = await menu.boundingBox();
  // Same side: menu's right edge near the button (Arabic composer start side).
  expect(Math.abs(menuBox.x - btnBox.x)).toBeLessThan(80);
  await page.screenshot({ path: `${SHOTS}/messenger-attach-anchored-1920x852.png` });
});

test("Instagram Direct: empty search keeps the open thread", async ({ page }) => {
  await boot(page, "instagram", "/instagram/direct/t/c1");
  await expect(page.getByText("الهودي متاح؟")).toBeVisible({ timeout: 15_000 });
  const search = page.getByLabel(/بحث في المحادثات|Search chats/);
  await search.fill("zzz-no-match");
  await expect(page.getByTestId("inbox-empty-text")).toBeVisible({ timeout: 5_000 });
  await expect(page.getByText("الهودي متاح؟")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/instagram-direct-search-keeps-thread-1920x852.png` });
});

test("WhatsApp filters reveal more pills as the list widens, overflow in dropdown", async ({ page }) => {
  await boot(page, "whatsapp", null, 560);
  await expect(page.getByTestId("chat-filters")).toBeVisible({ timeout: 15_000 });
  // Wide list: waiting/approvals pills appear in the row itself.
  await expect(page.getByTestId("tab-waiting")).toBeVisible();
  await expect(page.getByTestId("filter-count-all")).toHaveText("8");
  await expect(page.getByTestId("filter-count-unread")).toHaveText("6");
  const row = await page.getByTestId("chat-filters").boundingBox();
  expect(row.height).toBeLessThan(48);
  await page.screenshot({ path: `${SHOTS}/whatsapp-filters-wide-1920x852.png` });
});

test("WhatsApp filter dropdown is painted at mid width and closes Escape/outside", async ({ page }) => {
  await boot(page, "whatsapp", null, 400);
  await expect(page.getByTestId("chat-filters")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("tab-more").click();
  await expectMenuPainted(page);
  await page.screenshot({ path: `${SHOTS}/whatsapp-filters-dropdown-mid-1920x852.png` });
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("tab-more-menu")).toHaveCount(0);
  await page.getByTestId("tab-more").click();
  await expectMenuPainted(page);
  await page.mouse.click(1500, 700);
  await expect(page.getByTestId("tab-more-menu")).toHaveCount(0);
  // Toggle still works (outside-close must not fight the button).
  await page.getByTestId("tab-more").click();
  await expectMenuPainted(page);
  await page.getByTestId("tab-more").click();
  await expect(page.getByTestId("tab-more-menu")).toHaveCount(0);
});

test("Instagram: business strip off main surface, toggle reveals it; assignment filters behind toggle", async ({ page }) => {
  await boot(page, "instagram");
  await expect(page.getByTestId("ig-biz-tools-toggle")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("biz-tools-strip")).toHaveCount(0);
  await expect(page.getByTestId("assignment-filter-all")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/instagram-clean-1920x852.png` });
  await page.getByTestId("ig-biz-tools-toggle").click();
  await expect(page.getByTestId("biz-tools-strip")).toBeVisible();
  await page.getByTestId("ig-assignment-toggle").click();
  await expect(page.getByTestId("assignment-filter-all")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/instagram-tools-open-1920x852.png` });
});

test("Messenger: own surface, slim one-row business strip", async ({ page }) => {
  await boot(page, "messenger");
  await expect(page.getByTestId("messenger-composer")).toBeVisible({ timeout: 15_000 });
  const strip = await page.getByTestId("biz-tools-strip").boundingBox();
  expect(strip.height).toBeLessThan(44);
  await page.screenshot({ path: `${SHOTS}/messenger-own-1920x852.png` });
});

test("Messenger + assignment filters: zero counts always render (approvals/mine 0)", async ({ page }) => {
  await boot(page, "messenger", null, 560);
  await expect(page.getByTestId("responsive-filters")).toBeVisible({ timeout: 15_000 });
  // Wide: every pill in the row, zero counts painted like WhatsApp.
  await expect(page.getByTestId("filter-count-approvals")).toHaveText("0");
  await expect(page.getByTestId("filter-count-mine")).toHaveText("0");
  await expect(page.getByTestId("filter-count-all")).toHaveText("8");
  await page.screenshot({ path: "../../inbox-live561-shots/messenger-zero-counts-wide-1920x852.png" });
});

test("Messenger narrow: zero counts inside the overflow dropdown", async ({ page }) => {
  await boot(page, "messenger", null, 280);
  await expect(page.getByTestId("responsive-filters")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("filter-more").click();
  await expect(page.getByTestId("filter-more-menu")).toBeVisible();
  await expect(page.getByTestId("filter-count-approvals")).toHaveText("0");
  await expect(page.getByTestId("filter-count-mine")).toHaveText("0");
  await page.screenshot({ path: "../../inbox-live561-shots/messenger-zero-counts-dropdown-1920x852.png" });
});

test("Telegram/Instagram assignment filters: mine 0 renders", async ({ page }) => {
  await boot(page, "telegram");
  await expect(page.getByTestId("assignment-filter-mine")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("filter-count-mine")).toHaveText("0");
  await boot(page, "instagram");
  await page.getByTestId("ig-assignment-toggle").click();
  await expect(page.getByTestId("assignment-filter-mine")).toBeVisible();
  await expect(page.getByTestId("filter-count-mine")).toHaveText("0");
});
