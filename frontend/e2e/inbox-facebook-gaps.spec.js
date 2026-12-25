import { expect, test } from "@playwright/test";

const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const T0 = new Date(Date.now() - 3600e3).toISOString();

test("facebook page tools + pin/hide menu + insights range", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 852 });
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const p = new URL(req.url()).pathname.replace("/api/v1", "");
    const send = (d, s = 200) =>
      route.fulfill({ status: s, contentType: "application/json", body: JSON.stringify(d) });
    if (p === "/realtime/stream-token") return send({ stream_token: "x" });
    if (p === "/realtime/events")
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p === "/auth/me")
      return send({ id: "u", email: "o@shop.com", full_name: "O", is_platform_admin: false, tenants: [{ id: "t", name: "T", role: "owner" }] });
    if (p === "/channels/status")
      return send([{ provider: "facebook", connected: true, enabled_for_me: true, locked: false, lifecycle: "connected", webhook_status: "active" }]);
    if (p === "/facebook/page") return send({ id: "111", name: "My Shop", followers_count: 1200, about: "shoes" });
    if (p === "/facebook/scheduled") return send({ items: [] });
    if (p === "/facebook/posts" && req.method() === "GET")
      return send({ items: [{ id: "p1", message: "new shoes", picture: "", type: "STATUS", permalink: "https://fb.com/p1", reactions: 4, comments: 0, posted_at: T0 }] });
    if (p === "/facebook/page/editable-fields") return send({ about: "shoes", website: "https://shop.example", phone: "0100" });
    if (p === "/facebook/albums") return send({ items: [{ id: "a1", name: "Winter", count: 3 }] });
    if (p === "/facebook/insights")
      return send({ metrics: [{ name: "page_follows", values: [{ value: 1200 }] }, { name: "page_video_views", values: [{ value: 40 }, { value: 60 }] }], unavailable: [] });
    if (p === "/facebook/insights/catalog")
      return send({ metrics: [{ metric: "page_impressions", state: "removed", evidence: "Meta retired it" }] });
    return send({ items: [] });
  });
  await page.goto(`${ORIGIN}/facebook/posts`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("facebook-posts")).toBeVisible();
  await page.getByTestId("fb-page-tools").getByRole("button").first().click();
  await expect(page.getByText("Winter")).toBeVisible();
  await expect(page.locator('input[value="shoes"]')).toBeVisible();
  await page.screenshot({ path: "../inbox-facebook-shots/facebook-page-tools-1920x852.png" });
  // post menu pin/hide
  await page.getByRole("button", { name: /خيارات المنشور|Post options/ }).first().click();
  await expect(page.getByTestId("fb-post-pin")).toBeVisible();
  await expect(page.getByTestId("fb-post-hide")).toBeVisible();
  await page.screenshot({ path: "../inbox-facebook-shots/facebook-post-menu-1920x852.png" });
  await page.goto(`${ORIGIN}/facebook/insights`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("fb-insights-7d")).toBeVisible();
  await expect(page.getByText(/page_impressions/)).toBeVisible();
  await page.screenshot({ path: "../inbox-facebook-shots/facebook-insights-1920x852.png" });
});
