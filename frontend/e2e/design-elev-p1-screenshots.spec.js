import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

// Design elevation phase 1 — screenshot matrix for the surfaces the phase
// changed, fully mocked API (no production, no flags):
//   - #352 trust core: /verify-email (code entry, session opens to setup),
//     /setup (completable honest checklist), /dashboard EN (i18n apparel
//     title, was hardcoded Arabic).
//   - #353 trust prices: /{eg}/{ar,en}/apps/apparel plans section renders
//     the backend catalogue (GET /public/markets/eg), never invented tiers.
//   - #354 baseline: covered by the design-baseline CI job + artifact
//     (public/auth routes light/dark x desktop/mobile, reporting only).
// Screenshots land in P1_SHOT_DIR when set (CI artifact), else the
// Playwright output dir — same pattern as brand-marketing-workspace.spec.js.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";

const CATALOGUE = {
  plans: [
    {
      code: "starter", name: "Starter", custom_price: false,
      description_ar: "وصف الكتالوج", description_en: "Catalogue description",
      prices: [{ interval: "month", price: 777 }],
      features: { max_users: 3, ai_agents: 1, channels: ["whatsapp"] },
    },
    {
      code: "basic", name: "Basic", custom_price: false,
      description_ar: "وصف الكتالوج", description_en: "Catalogue description",
      prices: [{ interval: "month", price: 888 }],
      features: { max_users: 5, ai_agents: 1, channels: ["whatsapp", "messenger"] },
    },
    {
      code: "pro", name: "Pro", custom_price: false,
      description_ar: "وصف الكتالوج", description_en: "Catalogue description",
      prices: [{ interval: "month", price: 999 }],
      features: { max_users: 10, ai_agents: 2, channels: ["whatsapp", "messenger", "instagram"] },
    },
    {
      code: "business", name: "Business", custom_price: false,
      description_ar: "وصف الكتالوج", description_en: "Catalogue description",
      prices: [{ interval: "month", price: 1111 }],
      features: { max_users: 25, ai_agents: 3, channels: ["whatsapp", "messenger", "instagram"] },
    },
    {
      code: "enterprise", name: "Enterprise", custom_price: true,
      description_ar: "", description_en: "",
      prices: [],
      features: { max_users: null, ai_agents: null, channels: "*" },
    },
  ],
};

function mockApi({ signedIn = true, setupStage = false } = {}) {
  return async (route) => {
    const u = new URL(route.request().url());
    const p = u.pathname.replace(/^\/api\/v1/, "");
    const send = (d, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(d) });
    if (p === "/auth/me") {
      if (!signedIn) return send({ detail: "unauthenticated" }, 401);
      return send({
        id: "u1", email: "owner@example.com", full_name: "صاحب المتجر",
        is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "متجر الشتا", vertical: "apparel", role_code: "owner" }],
        tenants: [{ id: "t1", name: "متجر الشتا", slug: "winter", role_code: "owner", vertical: "apparel" }],
      });
    }
    if (p === "/billing/subscription")
      return send({
        plan: { code: "business" },
        entitled_applications: ["retail.core", "growth.marketing"],
        application_plans: { "growth.marketing": { code: "business", name: "Business" } },
      });
    if (p === "/analytics/dashboard")
      return send({
        products_active: setupStage ? 3 : 12,
        low_stock_count: 3,
        out_of_stock_count: 1,
        customers: 42,
        ai_orders_30d: 5,
        conversations: { unread: 2, open: 4 },
      });
    if (p === "/analytics/overview")
      return send({
        net_revenue: setupStage ? "0" : "12500",
        gross_revenue: setupStage ? "0" : "14000",
        refunded_amount: setupStage ? "0" : "1500",
        orders_count: setupStage ? 0 : 7,
        net_aov: setupStage ? null : "1785",
        currency: "EGP",
        daily_series: setupStage ? [] : [
          { day: "2026-12-12", net_revenue: "4000", orders_count: 2 },
          { day: "2026-12-13", net_revenue: "4500", orders_count: 3 },
          { day: "2026-12-14", net_revenue: "4000", orders_count: 2 },
        ],
      });
    if (p === "/integrations") return send([]);
    if (p === "/pos/manager-pins/me") return send({ has_pin: false });
    if (p === "/settings/effective")
      return send({
        "business.trade_name": { value: "متجر الشتا" },
        "business.phone": { value: "01000000000" },
      });
    if (p === "/public/markets/eg") return send(CATALOGUE);
    if (p === "/auth/resend-verification") return send({ ok: true });
    return send({ items: [] });
  };
}

async function boot(page, { locale = "ar", theme = "light", signedIn = true, setupStage = false } = {}) {
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.addInitScript(({ locale: loc, theme: th }) => {
    // One locale store, three legacy keys (lib/authLocale.js).
    for (const key of ["fh_locale", "fihrist.locale", "salesos.lang"])
      localStorage.setItem(key, loc);
    localStorage.setItem("salesos.theme", th);
    localStorage.setItem("fihrist:last-app-id", "app1");
  }, { locale, theme });
  await page.route("**/api/v1/**", mockApi({ signedIn, setupStage }));
}

async function shot(page, testInfo, name, { fullPage = false } = {}) {
  const dir = process.env.P1_SHOT_DIR || testInfo.outputDir;
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage });
}

const DESKTOP = { width: 1440, height: 900 };
const MOBILE = { width: 390, height: 844 };

for (const [device, viewport, locale, theme] of [
  ["desktop", DESKTOP, "ar", "light"],
  ["desktop", DESKTOP, "en", "light"],
  ["desktop", DESKTOP, "ar", "dark"],
  ["mobile", MOBILE, "ar", "light"],
]) {
  test(`verify-email ${device} ${locale} ${theme}: code entry from signup`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await boot(page, { locale, theme, signedIn: false });
    await page.goto("/verify-email?email=owner@example.com&sent=1&returnTo=/setup", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByText(locale === "en" ? "Confirm your email" : "تأكيد البريد الإلكتروني").first(),
    ).toBeVisible();
    await expect(page.locator("#verify-email")).toHaveValue("owner@example.com");
    await expect(page.locator("#verify-submit")).toBeVisible();
    await page.waitForTimeout(250);
    await shot(page, testInfo, `verify-email-${device}-${locale}-${theme}`);
  });
}

for (const [device, viewport, locale, theme] of [
  ["desktop", DESKTOP, "ar", "light"],
  ["desktop", DESKTOP, "en", "light"],
  ["desktop", DESKTOP, "ar", "dark"],
  ["mobile", MOBILE, "ar", "light"],
]) {
  test(`setup ${device} ${locale} ${theme}: honest completable checklist`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await boot(page, { locale, theme, setupStage: true });
    await page.goto("/setup", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: locale === "en" ? "Set up your shop" : "جهّز متجرك" }),
    ).toBeVisible();
    // WhatsApp is Meta-blocked: excluded from the progress ceiling (4, not 5)
    // and labelled coming-soon, never a dead promise.
    const progress = page.getByRole("progressbar");
    await expect(progress).toHaveAttribute("aria-valuemax", "4");
    await expect(
      page.getByText(locale === "en" ? /Connect WhatsApp — coming soon/ : /اربط واتساب — قريبًا/).first(),
    ).toBeVisible();
    await page.waitForTimeout(250);
    await shot(page, testInfo, `setup-${device}-${locale}-${theme}`);
  });
}

for (const [device, viewport, locale, theme] of [
  ["desktop", DESKTOP, "en", "light"],
  ["desktop", DESKTOP, "en", "dark"],
  ["mobile", MOBILE, "en", "light"],
  ["desktop", DESKTOP, "ar", "light"],
]) {
  test(`dashboard ${device} ${locale} ${theme}: apparel title in UI language`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await boot(page, { locale, theme });
    await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("apparel-dashboard")).toBeVisible();
    await expect(
      page.getByRole("heading", {
        name: locale === "en" ? /Apparel store dashboard/ : /لوحة تحكم متجر الملابس/,
      }),
    ).toBeVisible();
    if (locale === "en")
      await expect(page.getByText(/Last 30 days/).first()).toBeVisible();
    await page.waitForTimeout(250);
    await shot(page, testInfo, `dashboard-${device}-${locale}-${theme}`);
  });
}

for (const [device, viewport, locale] of [
  ["desktop", DESKTOP, "en"],
  ["desktop", DESKTOP, "ar"],
  ["mobile", MOBILE, "en"],
]) {
  test(`apparel prices ${device} ${locale}: catalogue plans only`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await boot(page, { locale, signedIn: false });
    await page.goto(`/eg/${locale}/apps/apparel`, { waitUntil: "domcontentloaded" });
    const heading = page.getByText(locale === "en" ? "Plans & Pricing" : "الخطط والأسعار").first();
    await expect(heading).toBeVisible();
    // 777 exists only in the mocked catalogue row: the page renders the
    // catalogue, it does not invent apparel-only tiers.
    await expect(page.getByText(/777/).first()).toBeVisible();
    await expect(page.locator('a[href*="plan=starter"]').first()).toBeVisible();
    await heading.scrollIntoViewIfNeeded();
    await page.waitForTimeout(250);
    await shot(page, testInfo, `apparel-prices-${device}-${locale}-light`);
    if (device === "desktop" && locale === "en")
      await shot(page, testInfo, "apparel-prices-desktop-en-light-full", { fullPage: true });
  });
}
