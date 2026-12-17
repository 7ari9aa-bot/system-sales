import { expect, test } from "@playwright/test";

// The floating voice circle (HAMED's spec): a small reactive circle on dashboard
// pages, draggable, tappable to start a call — against the same stateful-API
// stand-in pattern as memory-panel.spec.js. No real call is ever started: the
// voice-session endpoint refuses, and what is checked is the circle's
// behaviour (visible, tappable, draggable, surviving SPA navigation), not the
// WebRTC call itself — that needs a live browser + mic check.

test.beforeEach(async ({ page }) => {
  // The session lives in the csrf_token cookie (see memory-panel.spec.js):
  // without it AuthProvider sees no session and the dashboard redirects to
  // /login, where the circle correctly does not appear.
  await page.context().addCookies([
    { name: "csrf_token", value: "test", url: "http://127.0.0.1:4173" },
  ]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/api/v1", "");
    if (path === "/auth/me") {
      return route.fulfill({
        json: { id: "u1", email: "t@e.com", full_name: "T", role: "owner" },
      });
    }
    if (path === "/voice/sessions" && route.request().method() === "POST") {
      return route.fulfill({ status: 503, json: { detail: "voice unavailable in test" } });
    }
    // Lists by default (the memory-panel pattern): the assistant page calls
    // .find on its threads, and an object stub crashes it into the app's
    // error screen.
    return route.fulfill({ json: [] });
  });
});

test("the idle circle is visible on dashboard pages and hidden on the login page", async ({
  page,
}) => {
  await page.goto("/sales-assistant", { waitUntil: "domcontentloaded" });
  const circle = page.getByTestId("floating-voice-circle");
  await expect(circle).toBeVisible();
  await expect(circle).toHaveAttribute("aria-label", /ابدأ مكالمة صوتية/);

  await page.goto("/login", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("floating-voice-circle")).toHaveCount(0);
});

test("tapping the idle circle tries to start a voice session, and the circle survives", async ({
  page,
}) => {
  await page.goto("/sales-assistant", { waitUntil: "networkidle" });
  const circle = page.getByTestId("floating-voice-circle");
  await expect(circle).toBeVisible();

  const sessionRequest = page.waitForRequest(
    (request) => request.url().includes("/api/v1/voice/sessions") && request.method() === "POST",
  );
  await circle.evaluate((el) => el.click());
  await sessionRequest;
  // The refused session must not crash the circle or the page.
  await expect(circle).toBeVisible();
});

test("the circle survives SPA sidebar navigation", async ({ page }) => {
  await page.goto("/sales-assistant", { waitUntil: "domcontentloaded" });
  const circle = page.getByTestId("floating-voice-circle");
  await expect(circle).toBeVisible();

  await page.locator('a[href="/dashboard"]').first().click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(circle).toBeVisible();
});

test("the circle drags with the pointer and never covers the sidebar", async ({ page }) => {
  await page.goto("/sales-assistant", { waitUntil: "domcontentloaded" });
  const circle = page.getByTestId("floating-voice-circle");
  await expect(circle).toBeVisible();

  // Default spot: clear of the sidebar (bottom/end corner, away from the nav).
  const sidebar = page.locator("nav").first();
  const overlap = await page.evaluate(
    ([circleEl, navEl]) => {
      if (!circleEl || !navEl) return null;
      const c = circleEl.getBoundingClientRect();
      const n = navEl.getBoundingClientRect();
      return !(c.right <= n.left || c.left >= n.right || c.bottom <= n.top || c.top >= n.bottom);
    },
    [await circle.elementHandle(), await sidebar.elementHandle()],
  );
  expect(overlap, "the circle must not cover the sidebar").toBe(false);

  // Touch-drag (the owed check from the agent round): pointer drag moves it.
  // The default spot is the bottom/end corner, so drag up-left, away from the
  // viewport edges (a rightward drag would just clamp against the edge).
  const before = await circle.boundingBox();
  const cx = before.x + before.width / 2;
  const cy = before.y + before.height / 2;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 120, cy - 80, { steps: 8 });
  // while dragging, the circle follows the pointer
  const during = await circle.boundingBox();
  expect(Math.abs(during.x - before.x), "drag moves the circle horizontally").toBeGreaterThan(50);
  expect(Math.abs(during.y - before.y), "drag moves the circle vertically").toBeGreaterThan(30);
  await page.mouse.up();
  const after = await circle.boundingBox();
  // on release it docks back into the 96px safe gutter at the right edge, so the
  // resting circle never covers content; the vertical choice stays the owner's
  const viewportWidth = page.viewportSize().width;
  expect(after.x, "released circle docks in the safe gutter").toBeGreaterThanOrEqual(viewportWidth - 96);
  expect(Math.abs(after.y - before.y), "vertical drag choice is kept").toBeGreaterThan(30);
  expect(after.x, "dragged circle stays on screen").toBeGreaterThanOrEqual(0);
  expect(after.y, "dragged circle stays on screen").toBeGreaterThanOrEqual(0);
});
