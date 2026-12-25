import { expect, test } from "@playwright/test";

// WhatsApp retest + Instagram batch 1 (2026-12-25): 280px list, no visible
// filter scrollbar, IG right-click menus, attach menu, أنت: preview,
// gradient + avatar, details shifts composer. Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();
const SHOTS = "../inbox-wa-ig-shots";

async function boot(page, channel) {
  const longName = "سارة أحمد عبد الرحمن صاحبة الطلب الطويل";
  const rows = channel === "whatsapp"
    ? [{ id: "c1", channel, status: "open", customer_id: "cu1", customer_name: longName, customer_phone: "201001234567", unread_count: 2, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "معاينة طويلة جدًا لآخر رسالة من العميلة عن المقاس واللون والتوصيل", last_message_direction: "inbound", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false },
       { id: "c2", channel, status: "open", customer_id: "cu2", customer_name: "منى خالد", customer_phone: "201009999999", unread_count: 0, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "تمام شكرًا", last_message_direction: "outbound", last_message_status: "sent", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false }]
    : [{ id: "c1", channel, status: "open", customer_id: "cu1", customer_name: longName, customer_handle: "sara.shop", unread_count: 1, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "بعتنا التفاصيل", last_message_direction: "outbound", last_message_status: "sent", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false }];
  const messages = [
    { id: "m1", direction: "inbound", sender_type: "customer", body: "السلام عليكم، الهودي الأسود مقاس L متاح؟", created_at: now(), status: "received", content_type: "text", reactions: [] },
    { id: "m2", direction: "outbound", sender_type: "agent", body: "وعليكم السلام، أيوه متاح وبعتنا التفاصيل", created_at: now(), status: "sent", content_type: "text", reactions: [] },
  ];
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.addInitScript(() => {
    try { localStorage.setItem("fihrist:inboxChatListWidth:u", "280"); localStorage.setItem("fihrist:inboxChatListWidth", "280"); } catch {}
  });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1", "");
    const send = (data) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    if (p === "/realtime/stream-token") return send({ stream_token: "x" });
    if (p === "/realtime/events") return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p === "/auth/me") return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (p === "/channels/status") return send([{ channel, provider: channel, connected: true, account_name: "shop" }]);
    if (p === "/inbox") return send({ items: url.searchParams.get("archived") === "true" || (url.searchParams.get("channel") && url.searchParams.get("channel") !== channel) ? [] : rows, next_cursor: null, counts: { total: rows.length, waiting: 1, approvals: 0, mine: 0, unassigned: 1 } });
    if (p === "/conversations/c1/messages" && route.request().method() === "GET") return send({ items: messages, next_cursor: null });
    if (p.endsWith("/refresh-profile")) return send({ updated: false });
    return send({ items: [], next_cursor: null });
  });
  await page.goto(channel === "instagram" ? "/instagram/direct/inbox" : "/inbox?channel=whatsapp", { waitUntil: "domcontentloaded", timeout: 30_000 });
}

test("WhatsApp at 280px list: all filters visible wrapped, no scrollbar, rows stay inside", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  const filters = page.getByTestId("chat-filters");
  const bar = await filters.evaluate((e) => ({ sw: getComputedStyle(e).scrollbarWidth, overflow: e.scrollWidth > e.clientWidth, h: e.getBoundingClientRect().height }));
  expect(bar.sw).toBe("none");
  // Live test 2026-12-25: one clipped row hid 3 of 6 filters. They wrap now:
  // no horizontal overflow and every filter button is fully inside the bar.
  expect(bar.overflow).toBe(false);
  expect(bar.h).toBeLessThan(120);
  const visibleFilters = await filters.evaluate((e) => {
    const barRect = e.getBoundingClientRect();
    return [...e.querySelectorAll("button")].filter((b) => {
      const r = b.getBoundingClientRect();
      return r.left >= barRect.left - 1 && r.right <= barRect.right + 1 && r.width > 0;
    }).length;
  });
  expect(visibleFilters).toBe(6);
  const row = page.getByTestId("chat-row").first();
  const box = await row.boundingBox();
  expect(box.width).toBeLessThanOrEqual(300);
  const composer = await page.getByTestId("composer-input").evaluate((e) => ({ sw: getComputedStyle(e).scrollbarWidth, resize: getComputedStyle(e).resize }));
  expect(composer.sw).toBe("none");
  expect(composer.resize).toBe("none");
  await page.screenshot({ path: `${SHOTS}/whatsapp-280-populated-1920x852.png` });
  // profile: phone once
  await page.getByTestId("header-identity").click();
  await expect(page.getByTestId("contact-info")).toBeVisible();
  await expect(page.getByTestId("contact-phone")).toHaveCount(1);
  await page.screenshot({ path: `${SHOTS}/whatsapp-profile-1920x852.png` });
});

test("Instagram batch 1: أنت preview, gradient, avatar, sent, right-click, attach menu, details shift", async ({ page }) => {
  await boot(page, "instagram");
  await expect(page.getByText(/(أنت|You): بعتنا التفاصيل/)).toBeVisible({ timeout: 15_000 });
  await page.getByText(/سارة أحمد/).first().click();
  const mine = page.getByTestId("ig-bubble").filter({ hasText: "بعتنا التفاصيل" });
  await expect(mine).toBeVisible({ timeout: 15_000 });
  expect(await mine.evaluate((e) => getComputedStyle(e).backgroundImage)).toContain("linear-gradient");
  await expect(page.getByTestId("ig-peer-avatar").first()).toBeVisible();
  await expect(page.getByTestId("ig-sent")).toHaveCount(1);
  await expect(page.getByTestId("ig-seen")).toHaveCount(0);
  // identity card is compact
  const intro = await page.getByTestId("ig-thread-intro").boundingBox();
  expect(intro.height).toBeLessThan(170);
  await page.screenshot({ path: `${SHOTS}/instagram-populated-1920x852.png` });
  // right-click message at cursor
  const theirs = page.getByTestId("ig-bubble").filter({ hasText: "الهودي" });
  await theirs.click({ button: "right" });
  await expect(page.getByTestId("ig-message-menu")).toBeVisible();
  await expect(page.getByTestId("ig-menu-reply")).toBeVisible();
  await expect(page.getByTestId("ig-menu-copy")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/instagram-message-menu-1920x852.png` });
  await page.keyboard.press("Escape");
  // attachment button opens a menu
  await page.getByTestId("ig-attach-button").click();
  await expect(page.getByTestId("ig-attach-menu")).toBeVisible();
  await expect(page.getByTestId("ig-attach-media")).toBeVisible();
  await expect(page.getByTestId("ig-attach-document")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/instagram-attach-menu-1920x852.png` });
  await page.getByTestId("ig-attach-button").click();
  // emoji panel compact and closes after pick
  await page.getByLabel(/الرموز التعبيرية|Emoji picker/).first().click();
  const panel = page.getByTestId("emoji-panel");
  await expect(panel).toBeVisible();
  const panelBox = await panel.boundingBox();
  expect(panelBox.width).toBeLessThanOrEqual(345);
  await panel.getByRole("button", { name: "😀", exact: true }).first().click();
  await expect(panel).toBeHidden();
  // details shifts, does not cover composer
  const composerBefore = await page.getByTestId("ig-composer").boundingBox();
  await page.getByLabel(/معلومات المحادثة|Conversation information/).click();
  await page.waitForTimeout(400);
  const composerAfter = await page.getByTestId("ig-composer").boundingBox();
  expect(composerAfter.x + composerAfter.width).toBeLessThan(composerBefore.x + composerBefore.width - 200);
  await page.screenshot({ path: `${SHOTS}/instagram-details-1920x852.png` });
});

test("Instagram empty folder is consistent and keeps no thread open", async ({ page }) => {
  await boot(page, "instagram");
  await expect(page.getByText(/سارة أحمد/).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("link", { name: /العامة|General/ }).click();
  await expect(page.getByTestId("inbox-empty-text")).toContainText(/العامة|General/);
  await expect(page.getByTestId("ig-composer")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/instagram-empty-folder-1920x852.png` });
});

test("WhatsApp empty search state at 1920x852", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  await page.getByPlaceholder(/ابحث أو ابدأ|Search or start/).fill("zzzz-no-match");
  await expect(page.getByText(/لا نتائج مطابقة|No matching chats/)).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/whatsapp-empty-search-1920x852.png` });
});

test("motion: bubbles animate in, reduced-motion turns it off", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  const bubble = page.locator(".inbox-msg-in").first();
  await expect(bubble).toBeVisible();
  expect(await bubble.evaluate((e) => getComputedStyle(e).animationName)).toBe("inbox-msg-in");
  await page.screenshot({ path: `${SHOTS}/whatsapp-motion-frame-1920x852.png` });
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await bubble.evaluate((e) => getComputedStyle(e).animationName)).toBe("none");
  const row = page.getByTestId("chat-row").first();
  expect(await row.evaluate((e) => getComputedStyle(e).transitionProperty)).toBe("none");
});
