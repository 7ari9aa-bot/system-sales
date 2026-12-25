import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Website-chat widget on a sample shop page (mocked public API):
 * the closed loader iframe is bubble-sized and never blocks shop clicks,
 * prechat identity is sent, messages flow, unread badge + typing + CSAT work.
 */
const SHOTS = process.env.WEBCHAT_SHOTS || "test-results/webchat-shots";
fs.mkdirSync(SHOTS, { recursive: true });

const SHOP_HTML = `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>محل تجريبي</title><style>
body{font-family:system-ui;margin:0;background:#fff;color:#14201d}
header{padding:22px 36px;border-bottom:1px solid #e3e8e6;display:flex;justify-content:space-between}
main{padding:34px 36px} .grid{display:grid;grid-template-columns:repeat(4,1fr);gap:18px}
.card{border:1px solid #e3e8e6;border-radius:16px;padding:16px}
.card .ph{height:150px;border-radius:12px;background:linear-gradient(135deg,#e6f2f0,#f4f7f6)}
button.buy{margin-top:10px;background:#0f766e;color:#fff;border:0;border-radius:10px;padding:9px 16px;font-weight:700}
#corner-buy{position:fixed;bottom:30px;left:330px}
</style></head><body>
<header><strong>محل النور للملابس</strong><span>الرئيسية · المنتجات · تواصل</span></header>
<main><h1>تشكيلة الشتاء</h1><div class="grid">
${Array.from({ length: 8 }, (_, i) => `<div class="card"><div class="ph"></div><p>قميص شتوي ${i + 1}</p><strong>${450 + i * 50} ج.م</strong><br><button class="buy">أضف للسلة</button></div>`).join("")}
</div></main>
<button class="buy" id="corner-buy">اشتري دلوقتي</button>
<script src="/webchat-loader.js" data-key="test-key" data-lang="ar" async></script>
</body></html>`;

test("webchat widget: closed never blocks the shop, open chats end to end", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 852 });

  const state = {
    messages: [],
    sent: [],
    typing: false,
    csat: null,
    ended: false,
    seq: 0,
  };
  const push = (direction, body, extra = {}) => {
    state.seq += 1;
    state.messages.push({
      id: `m${state.seq}`,
      direction,
      sender_type: direction === "inbound" ? "customer" : "agent",
      body,
      media_url: null,
      media_type: null,
      content_type: "text",
      filename: null,
      status: direction === "inbound" ? "read" : "sent",
      csat_request: false,
      created_at: new Date(Date.now() + state.seq * 1000).toISOString(),
      ...extra,
    });
  };

  await page.route("**/shop-sample", (route) =>
    route.fulfill({ contentType: "text/html; charset=utf-8", body: SHOP_HTML }));
  await page.route("**/api/v1/webchat/test-key/config*", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        shop_name: "محل النور للملابس",
        allowed: true,
        widget: {
          color: "#0f766e", welcome_text: "أهلًا بيك في محل النور 👋 اسأل عن أي منتج أو مقاس",
          position: "end", prechat_enabled: true, prechat_required: false,
          proactive_enabled: true, proactive_text: "محتاج مساعدة في اختيار المقاس؟ 👋",
          proactive_delay_seconds: 3, allowed_domains: [], csat_enabled: true,
        },
        away: { has_hours: true, open_now: true, away_text: "", greeting_text: "" },
        uploads: { accept: "image/png,image/jpeg,application/pdf", max_bytes: { image: 10485760 } },
      }),
    }));
  await page.route("**/api/v1/webchat/test-key/messages*", async (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      const payload = JSON.parse(req.postData() || "{}");
      state.sent.push(payload);
      push("inbound", payload.body);
      // The shop answers: first a typing beat, then the reply.
      state.typing = true;
      setTimeout(() => {
        state.typing = false;
        push("outbound", "أهلًا بيك 🌸 المقاس لارج متاح، تحب أجهزهولك؟");
      }, 900);
      return route.fulfill({
        status: 201, contentType: "application/json",
        body: JSON.stringify({ ok: true, accepted: 1, session_token: "tok-1" }),
      });
    }
    const unread = state.messages.filter((m) => m.direction === "outbound" && m.status === "sent").length;
    return route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        items: state.messages,
        next_cursor: state.messages.length ? `c${state.seq}` : null,
        older_cursor: null, has_more: false,
        status: state.ended ? "closed" : "open",
        staff_typing: state.typing,
        unread,
        csat_requested: false,
      }),
    });
  });
  await page.route("**/api/v1/webchat/test-key/read", (route) => {
    state.messages.forEach((m) => { if (m.direction === "outbound") m.status = "read"; });
    return route.fulfill({ contentType: "application/json", body: '{"ok":true,"read":1}' });
  });
  await page.route("**/api/v1/webchat/test-key/typing", (route) =>
    route.fulfill({ contentType: "application/json", body: '{"ok":true}' }));
  await page.route("**/api/v1/webchat/test-key/end", (route) => {
    state.ended = true;
    return route.fulfill({ contentType: "application/json", body: '{"ok":true,"csat_enabled":true}' });
  });
  await page.route("**/api/v1/webchat/test-key/csat", async (route) => {
    state.csat = JSON.parse(route.request().postData() || "{}");
    return route.fulfill({ status: 201, contentType: "application/json", body: '{"ok":true}' });
  });

  await page.goto("/shop-sample");
  const frame = page.frameLocator("#fihrist-webchat-frame");
  await expect(frame.locator("#bubble")).toBeVisible();

  // Closed: bubble-sized iframe; the shop page under the panel area is clickable.
  const closedBox = await page.locator("#fihrist-webchat-frame").boundingBox();
  expect(closedBox.width).toBeLessThanOrEqual(90);
  expect(closedBox.height).toBeLessThanOrEqual(90);
  // A shop button sitting where the old fixed 392x620 iframe used to
  // swallow clicks is really clickable while the widget is closed.
  await page.locator("#corner-buy").click();
  await page.screenshot({ path: path.join(SHOTS, "01-shop-widget-closed.png") });

  // Proactive teaser appears, then opens the chat.
  await expect(frame.locator("#teaser")).toBeVisible({ timeout: 8000 });
  await page.screenshot({ path: path.join(SHOTS, "02-proactive-teaser.png") });
  await frame.locator("#teaser").click();
  await expect(frame.locator("#panel")).toBeVisible();
  await expect.poll(async () => (await page.locator("#fihrist-webchat-frame").boundingBox()).height)
    .toBeGreaterThan(500);
  const openBox = await page.locator("#fihrist-webchat-frame").boundingBox();
  expect(openBox.width).toBeGreaterThan(340);

  // Prechat identity, then a real message.
  await expect(frame.locator("#prechat")).toBeVisible();
  await frame.locator("#pc-name").fill("سارة محمد");
  await frame.locator("#pc-phone").fill("01001234567");
  await frame.locator("#pc-start").click();
  await page.screenshot({ path: path.join(SHOTS, "03-widget-open-prechat-done.png") });
  await frame.locator("#input").fill("عايزة القميص الشتوي مقاس لارج، متاح؟");
  await frame.locator("#send").click();
  await expect(frame.locator(".msg.me")).toContainText("مقاس لارج");
  expect(state.sent[0].visitor_name).toBe("سارة محمد");
  expect(state.sent[0].visitor_phone).toBe("01001234567");
  expect(state.sent[0].page_context.url).toContain("/shop-sample");

  // Staff typing dots, then the reply; read ticks on the visitor message.
  await expect(frame.locator(".msg.shop")).toContainText("المقاس لارج متاح", { timeout: 10000 });
  await expect(frame.locator(".msg.me .ticks")).toHaveText("✓✓");
  await page.screenshot({ path: path.join(SHOTS, "04-widget-conversation.png") });

  // Close, shop sends another reply, unread badge appears on the bubble.
  await frame.locator("#close-panel").click();
  await expect.poll(async () => (await page.locator("#fihrist-webchat-frame").boundingBox()).width)
    .toBeLessThanOrEqual(90);
  push("outbound", "وفي خصم ١٠٪ النهاردة 🎉");
  await expect(frame.locator("#badge")).toBeVisible({ timeout: 16000 });
  await expect(frame.locator("#badge")).toHaveText("1");
  await page.screenshot({ path: path.join(SHOTS, "05-unread-badge.png") });

  // Reopen (badge clears via real /read), end chat, rate it.
  await frame.locator("#bubble").click();
  await expect(frame.locator(".msg.shop").last()).toContainText("خصم");
  await frame.locator("#end-chat").click();
  await frame.locator("#end-confirm .primary").click();
  await expect(frame.locator("#csat")).toBeVisible();
  await frame.locator("#csat .stars button").nth(4).click();
  await frame.locator("#csat-comment").fill("رد سريع ومحترم");
  await page.screenshot({ path: path.join(SHOTS, "06-csat.png") });
  await frame.locator("#csat-send").click();
  await expect(frame.locator("#csat")).toContainText("شكرًا");
  expect(state.csat.rating).toBe(5);
});
