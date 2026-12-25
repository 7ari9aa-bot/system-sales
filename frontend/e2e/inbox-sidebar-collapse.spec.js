import { expect, test } from "@playwright/test";

// The FIHRIST sidebar is essential and never removed; it collapses to an
// icon rail (68px) like desktop WhatsApp's left rail, giving the inbox
// area the width. Expanded is 248px. Mocked HTTP only.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = () => new Date().toISOString();

test("sidebar collapses to icon rail and expands back, inbox gains width", async ({ page }) => {
  const row = { id: "c1", channel: "whatsapp", status: "open", customer_id: "cust-1", customer_name: "Sara Ahmed", customer_phone: "201001234567", unread_count: 2, assignee_user_id: null, last_message_at: now(), last_customer_message_at: now(), last_message_preview: "hi", last_message_content_type: "text", pinned_at: null, muted_until: null, archived_at: null, marked_unread: false };
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const send = (data) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    if (url.pathname === "/api/v1/auth/me") return send({ id: "u", email: "m@example.com", full_name: "M", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    if (url.pathname === "/api/v1/channels/status") return send([{ channel: "whatsapp", connected: true }]);
    if (url.pathname === "/api/v1/inbox") return send({ items: url.searchParams.get("archived") === "true" ? [] : [row], next_cursor: null, counts: { total: 1, waiting: 1, approvals: 0, mine: 0, unassigned: 1 } });
    if (url.pathname === "/api/v1/conversations/c1/messages") return send({ items: [{ id: "m1", direction: "inbound", body: "السلام عليكم", created_at: now(), status: "received", content_type: "text" }], next_cursor: null });
    return send({ items: [], next_cursor: null });
  });
  await page.goto("/inbox?channel=whatsapp", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("composer-input")).toBeVisible();
  const list = page.getByTestId("chat-list");
  const expandedList = await list.boundingBox();
  await page.screenshot({ path: "../../right-click-shots/sidebar-expanded-1920x852.png" });
  await page.getByRole("button", { name: /Collapse sidebar|طي الشريط الجانبي|تصغير/ }).first().click();
  await page.waitForTimeout(450);
  const collapsedList = await list.boundingBox();
  expect(collapsedList.x).toBeLessThan(expandedList.x - 150);
  await page.screenshot({ path: "../../right-click-shots/sidebar-collapsed-1920x852.png" });
  await page.getByRole("button", { name: /Expand sidebar|توسيع/ }).first().click();
  await page.waitForTimeout(450);
  const backList = await list.boundingBox();
  expect(Math.abs(backList.x - expandedList.x)).toBeLessThan(4);
});
