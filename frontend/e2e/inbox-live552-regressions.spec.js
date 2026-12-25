import { expect, test } from "@playwright/test";

// Live-test failures after PR #551/#552 (2026-12-25). Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();
const SHOTS = "../inbox-live552-shots";

async function boot(page, channel) {
  const rows = [{
    id: "c1", channel, status: "open", customer_id: "cu1",
    customer_name: "[تجريبي] ملك أحمد", customer_phone: "201001234567",
    customer_about: "أهلًا، ده حساب الشغل", customer_handle: "malak.shop",
    unread_count: 1, assignee_user_id: null, last_message_at: now(),
    last_customer_message_at: now(),
    last_message_preview: "تمام، المقاس L واللون الأسود Order #12345 جاهز للتوصيل بكرة إن شاء الله",
    last_message_direction: "inbound", last_message_content_type: "text",
    pinned_at: null, muted_until: null, archived_at: null, marked_unread: false,
  }];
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
    if (p === "/inbox") return send({ items: url.searchParams.get("archived") === "true" || (url.searchParams.get("channel") && url.searchParams.get("channel") !== channel) ? [] : rows, next_cursor: null, counts: { total: 1, waiting: 1, approvals: 0, mine: 0, unassigned: 1 } });
    if (p === "/conversations/c1/messages" && route.request().method() === "GET") return send({ items: messages, next_cursor: null });
    if (p === "/conversations/c1/messages") return send({ id: "m3", direction: "outbound", sender_type: "agent", body: "رسالة اختبار", created_at: now(), status: "sent", content_type: "text", reactions: [] });
    if (p === "/customers/cu1") return send({ id: "cu1", name: "[تجريبي] ملك أحمد", phone: "201001234567", about: "أهلًا، ده حساب الشغل", lifetime_value: 0 });
    if (p.endsWith("/refresh-profile")) return send({ updated: false });
    return send({ items: [], next_cursor: null });
  });
  await page.goto(channel === "instagram" ? "/instagram/direct/inbox" : "/inbox?channel=whatsapp", { waitUntil: "domcontentloaded", timeout: 30_000 });
}

async function rightClickNear(page, locator, menuTestId) {
  const box = await locator.boundingBox();
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.click(x, y, { button: "right" });
  const menu = page.getByTestId(menuTestId);
  await expect(menu).toBeVisible({ timeout: 5_000 });
  const menuBox = await menu.boundingBox();
  // The menu opens at the cursor (clamped to the viewport), never far away.
  expect(Math.abs(menuBox.x - x)).toBeLessThan(280);
  expect(Math.abs(menuBox.y - y)).toBeLessThan(280);
  return menu;
}

test("WhatsApp: right-click outgoing/incoming keeps bubbles, menu at cursor; filters all visible; profile clean", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  const outgoing = page.getByTestId("whatsapp-bubble").filter({ hasText: "بعتنا التفاصيل" });
  const incoming = page.getByTestId("whatsapp-bubble").filter({ hasText: "الهودي" });
  await expect(outgoing).toBeVisible();
  await rightClickNear(page, outgoing, "message-menu");
  await expect(outgoing).toBeVisible();
  await expect(incoming).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/whatsapp-right-click-outgoing-1920x852.png` });
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("message-menu")).toHaveCount(0);
  await rightClickNear(page, incoming, "message-menu");
  await expect(outgoing).toBeVisible();
  await page.keyboard.press("Escape");

  // All six filters fully inside the 280px list, none clipped away.
  const filters = page.getByTestId("chat-filters");
  const filterBox = await filters.boundingBox();
  const tabs = filters.getByRole("tab");
  await expect(tabs).toHaveCount(6);
  for (let i = 0; i < 6; i += 1) {
    const b = await tabs.nth(i).boundingBox();
    expect(b.x).toBeGreaterThanOrEqual(filterBox.x - 1);
    expect(b.x + b.width).toBeLessThanOrEqual(filterBox.x + filterBox.width + 1);
  }

  // Profile: initials from the real name (not the [تجريبي] tag), phone + about.
  await page.getByTestId("header-identity").click();
  await expect(page.getByTestId("contact-info")).toBeVisible();
  const avatarText = await page.getByTestId("contact-avatar").innerText();
  expect(avatarText).not.toContain("[");
  expect(avatarText.trim()).toBe("مأ");
  await expect(page.getByTestId("contact-phone")).toBeVisible();
  await expect(page.getByTestId("info-about-text")).toContainText("حساب الشغل");
  await page.screenshot({ path: `${SHOTS}/whatsapp-profile-1920x852.png` });
});

test("Instagram: message menu visible at cursor, row menu closes, panels never overlap or resurrect", async ({ page }) => {
  await boot(page, "instagram");
  await page.getByText(/ملك أحمد/).first().click();
  const incoming = page.getByTestId("ig-bubble").filter({ hasText: "الهودي" });
  await expect(incoming).toBeVisible({ timeout: 15_000 });
  await rightClickNear(page, incoming, "ig-message-menu");
  await page.screenshot({ path: `${SHOTS}/instagram-message-menu-1920x852.png` });
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("ig-message-menu")).toHaveCount(0);

  // Row menu: Escape closes, outside click closes.
  const row = page.getByText(/ملك أحمد/).first();
  await row.click({ button: "right" });
  await expect(page.getByTestId("ig-row-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("ig-row-menu")).toHaveCount(0);
  await row.click({ button: "right" });
  await expect(page.getByTestId("ig-row-menu")).toBeVisible();
  await page.mouse.click(1500, 400);
  await expect(page.getByTestId("ig-row-menu")).toHaveCount(0);

  // Emoji and attachment panels are mutually exclusive.
  await page.getByTestId("ig-attach-button").click();
  await expect(page.getByTestId("ig-attach-menu")).toBeVisible();
  await page.getByLabel(/الرموز التعبيرية|Emoji picker/).first().click();
  await expect(page.getByTestId("emoji-panel")).toBeVisible();
  await expect(page.getByTestId("ig-attach-menu")).toHaveCount(0);
  await page.getByTestId("ig-attach-button").click();
  await expect(page.getByTestId("ig-attach-menu")).toBeVisible();
  await expect(page.getByTestId("emoji-panel")).toHaveCount(0);

  // Typing then sending must not resurrect the attachment menu over the bubble.
  const input = page.getByPlaceholder(/اكتب|Type|رسالة/).first();
  await input.fill("رسالة اختبار");
  await page.getByRole("button", { name: /إرسال|Send/ }).last().click();
  await page.waitForTimeout(600);
  await expect(page.getByTestId("ig-attach-menu")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/instagram-after-send-1920x852.png` });
});

test("Instagram empty view: list and thread pane say the same thing", async ({ page }) => {
  await boot(page, "instagram");
  await expect(page.getByText(/ملك أحمد/).first()).toBeVisible({ timeout: 15_000 });
  await page.getByLabel(/بحث في المحادثات|Search chats/).fill("zzzz-no-match");
  const listText = (await page.getByTestId("inbox-empty-text").innerText()).trim();
  expect(listText.length).toBeGreaterThan(0);
  await expect(page.getByTestId("chat-empty-text")).toHaveText(listText);
  await page.screenshot({ path: `${SHOTS}/instagram-empty-1920x852.png` });
});

test("motion is observable and reduced-motion still disables it", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  const bubble = page.locator(".inbox-msg-in").first();
  const duration = await bubble.evaluate((e) => parseFloat(getComputedStyle(e).animationDuration));
  expect(duration).toBeGreaterThanOrEqual(0.28);
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await bubble.evaluate((e) => getComputedStyle(e).animationName)).toBe("none");
});

test("WhatsApp voice preview is a compact bubble card, conversation still visible", async ({ page }) => {
  await boot(page, "whatsapp");
  await expect(page.getByTestId("composer-input")).toBeVisible({ timeout: 15_000 });
  // Pick an audio file through the attachment menu's document/audio path if
  // present; otherwise inject via the hidden file input the composer owns.
  const input = page.locator('input[type="file"]').first();
  await input.setInputFiles({ name: "voice-1798198885298.m4a", mimeType: "audio/mp4", buffer: Buffer.from([0, 1, 2, 3]) });
  const preview = page.getByTestId("voice-preview");
  await expect(preview).toBeVisible({ timeout: 10_000 });
  const box = await preview.boundingBox();
  expect(box.height).toBeLessThan(260);
  expect(box.width).toBeLessThan(700);
  await expect(page.getByText("voice-1798198885298.m4a")).toHaveCount(0);
  await expect(page.getByTestId("voice-preview-wave")).toBeVisible();
  await expect(page.getByTestId("voice-preview-speed")).toBeVisible();
  await expect(page.getByTestId("attach-caption")).toHaveCount(0);
  await expect(page.getByTestId("whatsapp-bubble").first()).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/whatsapp-voice-preview-1920x852.png` });
});
