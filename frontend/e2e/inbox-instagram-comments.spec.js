import { expect, test } from "@playwright/test";

// Comments in the post view on a REAL account: it must show what the platform returned, wait for the platform
// before claiming anything was sent, and say so out loud when something fails.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const T0 = new Date(Date.now() - 3600e3).toISOString();
const OLD = new Date(Date.now() - 9 * 24 * 3600e3).toISOString();

function makeApi({ posts, comments, failNext = {}, insights }) {
  const calls = [];
  const state = { comments: structuredClone(comments), failNext: { ...failNext }, insights: insights ?? null };
  const handler = async (route) => {
    const req = route.request();
    const u = new URL(req.url());
    const send = (d, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(d) });
    const p = u.pathname.replace("/api/v1", "");
    if (p === "/auth/me") return send({ id: "u", email: "owner@shop.com", full_name: "Owner", is_platform_admin: false, tenants: [{ id: "t", name: "T", role: "owner" }] });
    if (p === "/channels/status") return send([{ provider: "instagram", connected: true, enabled_for_me: true, locked: false, lifecycle: "connected", webhook_status: "active", account_name: "shop" }]);
    if (p === "/inbox") return send({ items: [], next_cursor: null });
    if (p === "/social/posts") return send({ items: posts });
    let m = p.match(/^\/social\/posts\/([^/]+)\/comments-enabled$/);
    if (m) {
      calls.push({ key: "comments-enabled", id: m[1], body: req.postDataJSON?.() ?? null });
      if (state.failNext["comments-enabled"]) { delete state.failNext["comments-enabled"]; return send({ detail: "Instagram said no" }, 502); }
      return send({ post_id: m[1], comments_enabled: req.postDataJSON().enabled });
    }
    m = p.match(/^\/social\/posts\/([^/]+)\/comments$/);
    if (m) return send({ items: state.comments.filter((c) => c.post_id === m[1]) });
    m = p.match(/^\/social\/posts\/([^/]+)\/insights$/);
    if (m) {
      // a read, not an action: it stays out of `calls`, which the tests use to check what was changed
      // the real server's shape for a Meta refusal: a 502 with our envelope code
      if (state.failNext.insights) return send({ error: { code: "external_provider_error", message: "Instagram said no", retryable: true } }, 502);
      return send({ post_id: m[1], metrics: state.insights ?? { reach: 120, views: 340, saved: 0, shares: null, total_interactions: 18 } });
    }
    m = p.match(/^\/social\/comments\/([^/]+)(\/(reply|hide|private-reply))?$/);
    if (m) {
      const [, id, , action] = m;
      const key = action || "delete";
      calls.push({ key, id, body: req.postDataJSON?.() ?? null });
      if (state.failNext[key]) { delete state.failNext[key]; return send({ detail: "Instagram said no" }, 502); }
      const c = state.comments.find((x) => x.id === id);
      if (action === "hide") c.status = req.postDataJSON().hidden ? "hidden" : "visible";
      if (action === "private-reply") c.private_replied_at = T0;
      if (action === "reply") state.comments.push({ id: `r-${calls.length}`, post_id: c.post_id, parent_id: c.parent_id || c.id, username: "shop", body: req.postDataJSON().text, status: "visible", is_page_reply: true, commented_at: T0, like_count: 0 });
      if (!action) state.comments = state.comments.filter((x) => x.id !== id);
      return action === "private-reply" ? send({ message_id: "dm1" }, 201) : action ? send({}, 200) : route.fulfill({ status: 204 });
    }
    return send({ items: [], next_cursor: null });
  };
  return { handler, calls, state };
}

const POST = { id: "p1", caption: "new shoes", media_type: "IMAGE", media_url: "", like_count: 3, comments_count: 2, comments_enabled: true, posted_at: T0 };
const C1 = { id: "c1", post_id: "p1", parent_id: null, username: "sara", body: "how much?", status: "visible", is_page_reply: false, commented_at: T0, like_count: 1 };
const C2 = { id: "c2", post_id: "p1", parent_id: null, username: "omar", body: "too late", status: "visible", is_page_reply: false, commented_at: OLD, like_count: 0 };

const menu = async (page, n = 0) => { await page.getByRole("button", { name: /Comment options|خيارات التعليق/ }).nth(n).click(); };

async function open(page, api) {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", api.handler);
  await page.goto("/instagram/p/p1", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("ig-comment").first()).toBeVisible({ timeout: 15_000 });
}

test("a real account sees its real comments, not the demo data", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1, C2] });
  await open(page, api);
  await expect(page.getByText("how much?")).toBeVisible();
  await expect(page.getByText("new shoes").first()).toBeVisible();
  await expect(page.getByText(/Demo data|بيانات تجريبية/)).toHaveCount(0);
});

test("a reply that fails keeps what was typed and says so", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1], failNext: { reply: true } });
  await open(page, api);
  await page.getByRole("button", { name: /^(Reply|رد)$/ }).first().click();
  const box = page.locator("#instagram-comment-reply");
  await box.fill("we have it in 42");
  await box.press("Enter");
  await expect(page.getByTestId("ig-action-error")).toContainText("Instagram said no");
  await expect(box).toHaveValue("we have it in 42");
  await expect(page.getByText("we have it in 42")).toHaveCount(1); // only in the box, never in the thread
  await box.press("Enter"); // the retry goes through
  await expect(page.getByTestId("ig-action-error")).toHaveCount(0);
  await expect(page.getByText("we have it in 42")).toHaveCount(1);
  await expect(page.getByTestId("ig-comment")).toHaveCount(2);
  expect(api.calls.filter((c) => c.key === "reply")).toHaveLength(2);
});

test("hiding marks the comment and can be undone", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1] });
  await open(page, api);
  await menu(page);
  await page.getByTestId("ig-hide").click();
  await expect(page.getByTestId("ig-hidden-badge")).toBeVisible();
  await expect(page.getByTestId("ig-comment").first()).toHaveAttribute("data-hidden", "true");
  await menu(page);
  await page.getByTestId("ig-hide").click();
  await expect(page.getByTestId("ig-hidden-badge")).toHaveCount(0);
  expect(api.calls.map((c) => c.body.hidden)).toEqual([true, false]);
});

test("deleting asks first, and removes the comment only after Instagram agreed", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1] });
  await open(page, api);
  page.once("dialog", (d) => d.dismiss());
  await menu(page);
  await page.getByTestId("ig-delete").click();
  expect(api.calls).toHaveLength(0);
  page.once("dialog", (d) => d.accept());
  await menu(page);
  await page.getByTestId("ig-delete").click();
  await expect(page.getByText("how much?")).toHaveCount(0);
  expect(api.calls).toEqual([{ key: "delete", id: "c1", body: null }]);
});

test("a private reply is one-shot and blocked after 7 days", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1, C2] });
  await open(page, api);
  const buttons = page.getByTestId("ig-private-reply");
  await menu(page, 0);
  await menu(page, 1);
  await expect(buttons.nth(1)).toBeDisabled(); // the 9-day-old comment
  await buttons.nth(0).click();
  await expect(page.getByTestId("ig-private-banner")).toContainText("sara");
  const box = page.locator("#instagram-comment-reply");
  await box.fill("price is 50");
  await box.press("Enter");
  await expect(page.getByTestId("ig-private-banner")).toHaveCount(0);
  await expect(buttons.nth(0)).toBeDisabled(); // already used its one reply
  expect(api.calls).toEqual([{ key: "private-reply", id: "c1", body: { text: "price is 50" } }]);
});

test("an account with no posts is told how to fix it, not shown a blank page", async ({ page }) => {
  const api = makeApi({ posts: [], comments: [] });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.route("**/api/v1/**", api.handler);
  await page.goto("/instagram/profile", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("ig-empty")).toContainText(/reconnect|أعد ربط/);
});

test("commenting can be turned off and on for a post, and a refusal is shown", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1], failNext: { "comments-enabled": true } });
  await open(page, api);
  const options = page.getByRole("button", { name: /Post options|خيارات المنشور/ });
  await options.click();
  await page.getByTestId("ig-toggle-comments").click();
  await expect(page.getByTestId("ig-action-error")).toBeVisible();
  await options.click();
  await page.getByTestId("ig-toggle-comments").click();
  await expect.poll(() => api.calls.filter((c) => c.key === "comments-enabled").length).toBe(2);
  expect(api.calls.filter((c) => c.key === "comments-enabled")[1]).toMatchObject({ id: "p1", body: { enabled: false } });
  await expect(page.getByText(/Commenting has been turned off|تم إيقاف التعليقات/)).toBeVisible();
  await options.click();
  await expect(page.getByTestId("ig-toggle-comments")).toHaveText(/Turn on commenting|تشغيل التعليقات/);
  await page.getByTestId("ig-toggle-comments").click();
  await expect.poll(() => api.calls.filter((c) => c.key === "comments-enabled").length).toBe(3);
  expect(api.calls.filter((c) => c.key === "comments-enabled")[2].body).toEqual({ enabled: true });
});

// Measured on instagram.com: name and time share one line (14px), the text sits under them, Reply is 12px, and there is no
// like heart on a comment because the API cannot like one.
test("a comment is laid out like Instagram's, with no decorative heart", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1] });
  await open(page, api);
  const first = page.getByTestId("ig-comment").first();
  // no heart: the API cannot like a comment, so no icon drawn with the heart path may sit on one
  await expect(first.locator('svg path[d^="M16.8 3.5c-2 0-3.7"]')).toHaveCount(0);
  const m = await first.evaluate((el) => {
    const bdi = el.querySelector("bdi").getBoundingClientRect();
    const time = el.querySelector("bdi + span").getBoundingClientRect();
    const replyBtn = [...el.querySelectorAll("button")].find((b) => /^(Reply|رد)$/.test(b.textContent.trim()));
    return { sameLine: Math.abs(bdi.y - time.y) < 4, replyBelow: replyBtn.getBoundingClientRect().y > bdi.y + 18, replySize: getComputedStyle(replyBtn).fontSize };
  });
  expect(m).toEqual({ sameLine: true, replyBelow: true, replySize: "12px" });
});

// Instagram's own numbers for a post. A real zero is shown as 0; a number Instagram has not produced yet is a dash.
test("post insights show real numbers, keep zero apart from no data, and say when they are not there yet", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1] });
  await open(page, api);
  await expect(page.getByTestId("ig-insights")).toBeVisible();
  await expect(page.getByTestId("ig-insight-reach")).toHaveText("120");
  await expect(page.getByTestId("ig-insight-saved")).toHaveText("0");
  await expect(page.getByTestId("ig-insight-shares")).toHaveText("—");
  await expect(page.getByTestId("ig-insights")).not.toContainText(/up to 48 hours|48 ساعة/);
});

test("a post with no insights yet says so instead of showing zeros", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1], insights: { reach: null, views: null, saved: null, shares: null, total_interactions: null } });
  await open(page, api);
  await expect(page.getByTestId("ig-insights")).toContainText(/up to 48 hours|48 ساعة/);
  await expect(page.getByTestId("ig-insight-reach")).toHaveText("—");
});

test("a failed insights request is reported, and the post still works", async ({ page }) => {
  const api = makeApi({ posts: [POST], comments: [C1], failNext: { insights: true } });
  await open(page, api);
  await expect(page.getByTestId("ig-insights-error")).toBeVisible();
  await expect(page.getByTestId("ig-comment").first()).toBeVisible();
});

// Ice breakers: an account-wide setting, up to 4 questions, shown on mobile only. Saved as typed, minus blanks.
async function openSettings(page, { asked = ["Hours?"], failPut = false } = {}) {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  const puts = [];
  const api = makeApi({ posts: [POST], comments: [C1] });
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const p = new URL(req.url()).pathname.replace("/api/v1", "");
    if (p === "/social/ice-breakers") {
      if (req.method() === "PUT") {
        puts.push(req.postDataJSON());
        if (failPut) return route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ detail: "Instagram said no" }) });
        asked = req.postDataJSON().questions;
      }
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ questions: asked }) });
    }
    return api.handler(route);
  });
  await page.goto("/instagram/settings", { waitUntil: "domcontentloaded", timeout: 30_000 });
  return puts;
}

test("ice breakers load, cap at four, refuse repeats and save without blanks", async ({ page }) => {
  const puts = await openSettings(page);
  const inputs = page.getByTestId("ig-ice-input");
  await expect(inputs).toHaveCount(1, { timeout: 15_000 });
  await expect(inputs.first()).toHaveValue("Hours?");
  await expect(page.getByText(/mobile app, not on desktop|الموبايل فقط/)).toBeVisible();
  await expect(page.getByTestId("ig-ice-save")).toBeDisabled(); // nothing changed yet
  for (let i = 0; i < 5; i += 1) { if (await page.getByTestId("ig-ice-add").count()) await page.getByTestId("ig-ice-add").click(); }
  await expect(inputs).toHaveCount(4);
  await expect(page.getByTestId("ig-ice-add")).toHaveCount(0);
  await inputs.nth(1).fill("Hours?");
  await expect(page.getByRole("alert")).toContainText(/differ|مختلفة/);
  await expect(page.getByTestId("ig-ice-save")).toBeDisabled();
  await inputs.nth(1).fill("Delivery?");
  await inputs.nth(2).fill("   "); // blank: not sent
  await page.getByTestId("ig-ice-save").click();
  await expect.poll(() => puts.at(-1)).toEqual({ questions: ["Hours?", "Delivery?"] });
  await expect(page.getByTestId("ig-ice-done")).toBeVisible();
  await expect(inputs).toHaveCount(2); // shows what Instagram now has
});

test("a refused ice breaker save is reported and keeps what was typed", async ({ page }) => {
  await openSettings(page, { failPut: true });
  const inputs = page.getByTestId("ig-ice-input");
  await expect(inputs).toHaveCount(1, { timeout: 15_000 });
  await inputs.first().fill("Hours today?");
  await page.getByTestId("ig-ice-save").click();
  await expect(page.getByTestId("ig-ice-error")).toBeVisible();
  await expect(inputs.first()).toHaveValue("Hours today?");
});
