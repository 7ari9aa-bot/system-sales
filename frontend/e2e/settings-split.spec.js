import { expect, test } from "@playwright/test";

// One function, one page (2026-12-16): channels / notifications / security
// home pages are link indexes; each function lives on its own page and no
// other function's controls crowd it. Only HTTP transport is mocked.

const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";

function payload(url, method) {
  const p = url.pathname.replace(/^\/api\/v1/, "");
  if (p === "/auth/me") {
    return {
      id: "user-1", email: "owner@nour.example", full_name: "حامد عادل",
      phone: "01001234567", is_active: true, mfa_enabled: false, email_verified: true,
      tenants: [{ id: "tenant-1", name: "بوتيك النور", slug: "nour", role_code: "owner", currency: "EGP", timezone: "Africa/Cairo" }],
    };
  }
  if (p === "/roles/me") return { role_code: "owner", permissions: ["settings:read", "settings:write"] };
  if (p === "/settings/definitions") return [];
  if (p === "/settings/effective") {
    const keys = url.searchParams.get("keys")?.split(",").filter(Boolean) || [];
    return Object.fromEntries(keys.map((key) => [key, { value: key.includes("threshold") || key.includes("timeout") ? 3 : true, scope: "tenant", is_default: false }]));
  }
  if (p === "/integrations") {
    return [
      { id: "i-wa", provider: "whatsapp", status: "connected", credentials_verified: true, display_name: "بوتيك النور", webhook_status: "receiving" },
      { id: "i-ms", provider: "messenger", status: "connected", credentials_verified: true, display_name: "بوتيك النور", webhook_status: "receiving" },
    ];
  }
  if (p === "/messenger/profile") return { settings: { greeting: [{ locale: "default", text: "أهلًا بك في متجرنا" }], get_started: { payload: "GET_STARTED" }, ice_breakers: [], persistent_menu: [] } };
  if (p === "/users/me/notification-preferences") {
    return {
      channels: [
        { channel: "in_app", enabled: true, locked: true },
        { channel: "email", enabled: true, locked: false },
        { channel: "push", enabled: false, locked: false },
      ],
      quiet_hours: { start: "22:00", end: "07:00", active_now: false },
      workspace: {}, timezone: "Africa/Cairo",
    };
  }
  if (p === "/auth/sessions") return [];
  if (p === "/billing/subscription") return { status: "active", plan: { code: "business", name: "الأعمال" } };
  if (p === "/users/me/closure-request") return null;
  if (method !== "GET") return {};
  if (/\/(items|list)$/.test(p)) return { items: [] };
  return {};
}

async function openSettings(page, route) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));
  await page.route("**/api/v1/**", (r) => {
    const url = new URL(r.request().url());
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload(url, r.request().method())) });
  });
  await page.goto(route, { waitUntil: "domcontentloaded" });
  // Wait for the route's own real content, never the loading skeleton:
  // SettingsPageSkeleton renders an <h1> with the route title, so waiting
  // on "main h1" passes while the page is still a skeleton and the
  // absence assertions below would pass vacuously. Each marker exists
  // only once that page's data has landed.
  const marker = READY_MARKERS[route];
  if (!marker) throw new Error(`openSettings: no readiness marker for ${route} — add its real-content testid`);
  await page.getByTestId(marker).waitFor({ state: "visible", timeout: 15000 });
  await expect(page.getByTestId("settings-page-skeleton")).toHaveCount(0);
  await expect(page.getByTestId("settings-content-skeleton")).toHaveCount(0);
}

// route -> testid that only the loaded page renders (not its skeleton).
const READY_MARKERS = {
  "/settings/channels": "rd-channels-card",
  "/settings/channels/manual-connect": "rd-manual-meta",
  "/settings/notifications": "rd-notif-functions",
  "/settings/notifications/quiet-hours": "rd-notif-card-quiet",
  "/settings/notifications/delivery": "rd-notif-card-channels",
  "/settings/notifications/test": "rd-notif-card-test",
  "/settings/security": "rd-security-functions",
  "/settings/security/devices": "rd-devices",
  "/settings/account": "rd-account-name",
};

test("channels: list page links to one page per function, nothing else crowds it", async ({ page }) => {
  await openSettings(page, "/settings/channels");
  await expect(page.getByTestId("rd-channels-card")).toBeVisible();
  await expect(page.getByTestId("rd-channels-link-messenger")).toBeVisible();
  await expect(page.getByTestId("rd-channels-link-whatsapp-templates")).toBeVisible();
  await expect(page.getByTestId("rd-channels-link-manual")).toBeVisible();
  await expect(page.getByTestId("rd-messenger-extras")).toHaveCount(0);
  await expect(page.getByTestId("rd-manual-meta")).toHaveCount(0);
  await expect(page.getByTestId("rd-quick-replies-note")).toHaveCount(0);

  await page.getByTestId("rd-channels-link-messenger").click();
  await expect(page).toHaveURL(/\/settings\/channels\/messenger-profile$/);
  await expect(page.getByTestId("rd-messenger-extras")).toBeVisible();
  await expect(page.getByTestId("rd-channels-card")).toHaveCount(0);

  await expect(page.getByTestId("rd-channels-back")).toBeVisible();
  await openSettings(page, "/settings/channels/manual-connect");
  await expect(page.getByTestId("rd-manual-meta")).toBeVisible();
  await expect(page.getByTestId("rd-manual-channel")).toBeVisible();
});

test("notifications: home is links only, each function alone on its page", async ({ page }) => {
  await openSettings(page, "/settings/notifications");
  await expect(page.getByTestId("rd-notif-functions")).toBeVisible();
  await expect(page.getByTestId("rd-notif-order_received")).toHaveCount(0);
  await expect(page.getByTestId("rd-sound-picker")).toHaveCount(0);

  await page.getByTestId("rd-notif-link-events").click();
  await expect(page).toHaveURL(/\/settings\/notifications\/events$/);
  await expect(page.getByTestId("rd-notif-card-events")).toBeVisible();
  await expect(page.getByTestId("rd-notif-card-sounds")).toHaveCount(0);

  await openSettings(page, "/settings/notifications/quiet-hours");
  await expect(page.getByTestId("rd-notif-card-quiet")).toBeVisible();
  await expect(page.getByTestId("rd-notif-card-events")).toHaveCount(0);
  await expect(page.getByTestId("rd-notif-back")).toBeVisible();

  await openSettings(page, "/settings/notifications/delivery");
  await expect(page.getByTestId("rd-notif-card-channels")).toBeVisible();
  await expect(page.getByTestId("rd-sound-picker")).toHaveCount(0);

  await openSettings(page, "/settings/notifications/test");
  await expect(page.getByTestId("rd-notif-card-test")).toBeVisible();
  await expect(page.getByTestId("rd-notif-card-quiet")).toHaveCount(0);
});

test("security: its own area; account page only links to it", async ({ page }) => {
  await openSettings(page, "/settings/security");
  await expect(page.getByTestId("rd-security-functions")).toBeVisible();
  await expect(page.getByTestId("rd-password-current")).toHaveCount(0);

  await page.getByTestId("rd-security-link-password").click();
  await expect(page).toHaveURL(/\/settings\/security\/password$/);
  await expect(page.getByTestId("rd-password-form")).toBeVisible();
  await expect(page.getByTestId("rd-mfa-status")).toHaveCount(0);

  await expect(page.getByTestId("rd-security-back")).toBeVisible();
  await openSettings(page, "/settings/security/devices");
  await expect(page.getByTestId("rd-devices")).toBeVisible();
  await expect(page.getByTestId("rd-password-form")).toHaveCount(0);

  await openSettings(page, "/settings/account");
  // The account page's own door to Security (SettingsFunctionNav), not the
  // settings sidebar's identically-named link — an unscoped role lookup
  // matches both and trips strict mode.
  const accountDoors = page.getByTestId("settings-function-nav");
  await expect(accountDoors.getByRole("link", { name: "الأمان", exact: true })).toHaveAttribute("href", "/settings/security");
  await expect(page.getByTestId("rd-password-current")).toHaveCount(0);
  await expect(page.getByTestId("rd-devices")).toHaveCount(0);
});
