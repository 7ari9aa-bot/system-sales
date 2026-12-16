import { expect, test } from "@playwright/test";

// Shop/general/account settings are independent function pages (HAMED,
// 2026-12-16): one function per page, a plain function nav between them,
// formal Arabic copy. Mocked HTTP only — this proves what the pages show,
// not backend persistence.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";

const EFFECTIVE = {
  "business.trade_name": { value: "بوتيك النور" },
  "business.phone": { value: "01001234567" },
  "business.email": { value: "hello@nour.example" },
  "business.website": { value: "https://nour.example" },
  "business.address.line1": { value: "12 شارع عباس العقاد" },
  "business.address.city": { value: "القاهرة" },
  "business.address.postal_code": { value: "11371" },
  "organization.multi_branch": { value: true },
  "team.session_timeout_minutes": { value: 10 },
};

async function setup(page) {
  await page.context().addCookies([
    { name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin },
  ]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const send = (data, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (path === "/api/v1/auth/me") {
      return send({
        id: "user-1",
        email: "owner@nour.example",
        full_name: "حامد عادل",
        email_verified: true,
        mfa_enabled: false,
        phone: "+20 100 123 4567",
        is_platform_admin: false,
        tenants: [{ id: "tenant-1", name: "بوتيك النور", slug: "nour", role_code: "owner" }],
      });
    }
    if (path === "/api/v1/roles/me") {
      return send({ role_code: "owner", permissions: ["settings:read", "settings:write"] });
    }
    if (path === "/api/v1/settings/effective") return send(EFFECTIVE);
    if (path === "/api/v1/settings/change-requests") return send([]);
    if (path === "/api/v1/hierarchy/workspaces") {
      return send({ items: [{ id: "w1", name: "بوتيك النور" }] });
    }
    if (path === "/api/v1/hierarchy/workspaces/w1/locations") {
      return send({
        items: [{ id: "b1", name: "الفرع الرئيسي", code: "MAIN", is_active: true, hours: null }],
      });
    }
    if (path === "/api/v1/tenants/tenant-1/currency") return send({ currency: "EGP" });
    if (path === "/api/v1/tenants/tenant-1/timezone") return send({ timezone: "Africa/Cairo" });
    if (path === "/api/v1/ai/store-policies") {
      return send({
        max_chars: 1500,
        items: [
          { key: "hours", title: "ساعات العمل", content: "السبت: من 9 صباحاً إلى 10 مساءً", published: true },
          { key: "warranty", title: "الضمان", content: "الضمان 30 يومًا", published: true },
        ],
      });
    }
    if (path === "/api/v1/auth/sessions") return send([]);
    if (path === "/api/v1/users/me/closure-request") return send(null);
    return send({});
  });
}

const SHOP_PAGES = [
  ["/settings/shop", "عام", "shop-general"],
  ["/settings/shop/hours", "ساعات العمل", "shop-hours"],
  ["/settings/shop/branches", "الفروع", "shop-branches"],
  ["/settings/shop/inventory", "المخزون والطلبات", "shop-inventory"],
  ["/settings/shop/purchasing", "المشتريات", "shop-purchasing"],
  ["/settings/shop/catalog", "المنتجات", "shop-catalog"],
  ["/settings/shop/policies", "سياسات المحل", "shop-policies"],
  ["/settings/shop/approvals", "طلبات الاعتماد", "shop-approvals"],
];

// Security is its own area (/settings/security/*, PR #378) — account
// keeps profile + closure, with a nav door to Security between them.
const ACCOUNT_PAGES = [
  ["/settings/account", "بياناتي", "account-profile"],
  ["/settings/account/closure", "إغلاق الحساب", "account-closure"],
];

test("shop functions are independent pages with a plain function nav", async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  await setup(page);
  for (const [route, navLabel, shot] of SHOP_PAGES) {
    await page.goto(route, { waitUntil: "domcontentloaded", timeout: 30_000 });
    const nav = page.getByTestId("settings-function-nav");
    await expect(nav).toBeVisible({ timeout: 60_000 });
    await expect(nav.getByRole("link", { name: navLabel, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await page.screenshot({ path: testInfo.outputPath(`${shot}.png`), fullPage: true });
  }
  // One function per page: the general page carries no hours editor,
  // no branches list, and no folded inventory section.
  await page.goto("/settings/shop", { waitUntil: "domcontentloaded" });
  await expect(page.getByLabel("اسم المحل")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("حفظ ساعات العمل")).toHaveCount(0);
  await expect(page.getByText("الفرع الرئيسي")).toHaveCount(0);
  // Approvals page shows its honest empty state, not a dead fold.
  await page.goto("/settings/shop/approvals", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("shop-approvals-empty")).toBeVisible({ timeout: 60_000 });
});

test("account functions are independent pages with a plain function nav", async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  await setup(page);
  for (const [route, navLabel, shot] of ACCOUNT_PAGES) {
    await page.goto(route, { waitUntil: "domcontentloaded", timeout: 30_000 });
    const nav = page.getByTestId("settings-function-nav");
    await expect(nav).toBeVisible({ timeout: 60_000 });
    await expect(nav.getByRole("link", { name: navLabel, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await page.screenshot({ path: testInfo.outputPath(`${shot}.png`), fullPage: true });
  }
  // The profile page no longer stacks password/devices/closure forms.
  await page.goto("/settings/account", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("rd-account-name")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("rd-password-current")).toHaveCount(0);
  await expect(page.getByTestId("rd-devices")).toHaveCount(0);
  await expect(page.getByTestId("rd-account-closure")).toHaveCount(0);
});

test("old addresses land on the right function page", async ({ page }) => {
  test.setTimeout(180_000);
  await setup(page);
  const cases = [
    ["/settings/account/security", "/settings/security"],
    ["/settings/account/devices", "/settings/security/devices"],
    ["/settings/account/email", "/settings/security/email"],
    ["/settings/account/security-policies", "/settings/security/policies"],
    ["/settings/account/privacy", "/settings/security/privacy"],
    ["/settings/email", "/settings/security/email"],
    ["/settings/login", "/settings/security/devices"],
    ["/settings/all", "/settings/shop/advanced"],
    ["/settings/advanced/activity", "/settings/shop/history"],
    ["/settings/locations/all-branches", "/settings/shop/branches"],
    ["/settings/store/working-hours", "/settings/shop/hours"],
  ];
  for (const [from, to] of cases) {
    await page.goto(from, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await expect(page).toHaveURL(new RegExp(`${to.replace(/\//g, "\\/")}$`), { timeout: 60_000 });
  }
});
