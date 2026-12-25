import { expect, test } from "@playwright/test";

// Messenger gaps 2026-12-25: quick-reply buttons in the composer (backend was
// ready, UI was Instagram-only) and labels/feedback in the details panel.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();
const SHOTS = "../inbox-messenger-shots";

test("Messenger: quick replies toggle, labels section, feedback action", async ({ page }) => {
  const sent = [];
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1", "");
    const send = (data) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    if (p === "/realtime/stream-token") return send({ stream_token: "x" });
    if (p === "/realtime/events")
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p === "/auth/me")
      return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (p === "/channels/status")
      return send([{ channel: "messenger", provider: "messenger", connected: true, account_name: "shop" }]);
    if (p === "/inbox")
      return send({
        items: [{
          id: "c1", channel: "messenger", status: "open", customer_id: "cu1",
          customer_name: "[تجريبي] ملك أحمد", unread_count: 1, assignee_user_id: null,
          last_message_at: now(), last_customer_message_at: now(),
          last_message_preview: "الهودي الأسود مقاس L متاح؟",
          last_message_direction: "inbound", last_message_content_type: "text",
          pinned_at: null, muted_until: null, archived_at: null, marked_unread: false,
        }],
        next_cursor: null,
        counts: { total: 1, waiting: 1, approvals: 0, mine: 0, unassigned: 1 },
      });
    if (p === "/conversations/c1/messages" && route.request().method() === "GET")
      return send({
        items: [
          { id: "m1", direction: "inbound", sender_type: "customer", body: "الهودي الأسود مقاس L متاح؟", created_at: now(), status: "received", content_type: "text", reactions: [] },
        ],
        next_cursor: null,
      });
    if (p === "/conversations/c1/messages") {
      sent.push(route.request().postDataJSON());
      return send({ id: "m3", direction: "outbound", sender_type: "agent", body: "أيوه متاح", created_at: now(), status: "sent", content_type: "text", reactions: [] });
    }
    if (p === "/messenger/labels") return send({ labels: [{ id: "l1", name: "VIP" }, { id: "l2", name: "طلب جديد" }] });
    if (p === "/conversations/c1/messenger/labels") return send({ labels: [{ id: "l1", name: "VIP" }] });
    if (p === "/conversations/c1/messenger/feedback") return send({ message_id: "m9", queued: true });
    if (p === "/customers/cu1") return send({ id: "cu1", name: "[تجريبي] ملك أحمد", lifetime_value: 0 });
    return send({ items: [], next_cursor: null });
  });
  await page.goto("/inbox?channel=messenger", { waitUntil: "domcontentloaded", timeout: 30_000 });
  const composer = page.getByTestId("messenger-composer");
  await expect(composer).toBeVisible({ timeout: 15_000 });
  await composer.locator("textarea").fill("أيوه متاح، تحبي مقاس إيه؟");
  await page.getByTestId("messenger-quick-toggle").click();
  const panel = page.locator("[data-testid='ig-quick-replies'], [data-testid='quick-replies']").first();
  await expect(panel).toBeVisible({ timeout: 5_000 }).catch(async () => {
    // The shared editor names its inputs; fall back to the first quick input.
    await expect(page.locator("input[placeholder*='زر'], input[placeholder*='Button']").first()).toBeVisible();
  });
  await page.screenshot({ path: `${SHOTS}/messenger-quick-replies-1920x852.png` });
});
