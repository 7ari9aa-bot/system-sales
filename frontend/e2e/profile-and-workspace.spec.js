import { expect, test } from "@playwright/test";

// The split this spec protects: the profile answers "who am I", the shop page answers "what is
// this shop". They used to be one page, so a person's name and the shop's currency sat under the
// same heading, and the assistant's dialect sat there too. Only HTTP is mocked, and the mock keeps
// state, so a save followed by a reload reads back what the server now holds.
const json = (route, data, status = 200) => route.fulfill({ status, json: data });

const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
  "base64",
);

async function setup(page, { lang = "en" } = {}) {
  const state = {
    fullName: "Merchant",
    tenantName: "Shop",
    namePuts: [],
    tenantNamePuts: [],
    avatarPuts: 0,
    avatarUrl: null,
    currencyPuts: 0,
  };
  await page.context().addCookies([
    { name: "csrf_token", value: "ui-test", url: new URL(process.env.BASE_URL || "http://127.0.0.1:4173").origin },
  ]);
  await page.addInitScript((locale) => localStorage.setItem("salesos.lang", locale), lang);
  const me = () => ({
    id: "user",
    email: "owner@example.com",
    full_name: state.fullName,
    avatar_url: state.avatarUrl,
    is_active: true,
    tenants: [{ id: "tenant", name: state.tenantName, slug: "shop-1", role_code: "owner" }],
  });

  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;

    if (path === "/api/v1/auth/me") return json(route, me());
    if (path === "/api/v1/users/me" && request.method() === "PATCH") {
      const body = request.postDataJSON();
      state.namePuts.push(body);
      // the server owns the stored value: collapse the whitespace and refuse to echo the input
      state.fullName = String(body.full_name).trim().replace(/\s+/g, " ");
      return json(route, me());
    }
    if (path === "/api/v1/users/me/avatar" && request.method() === "PUT") {
      state.avatarPuts += 1;
      state.avatarUrl = "/media/avatars/user.png";
      return json(route, me());
    }
    if (path === "/api/v1/tenants/tenant/name" && request.method() === "PUT") {
      const body = request.postDataJSON();
      state.tenantNamePuts.push(body);
      state.tenantName = String(body.name).trim().replace(/\s+/g, " ");
      return json(route, { tenant_id: "tenant", name: state.tenantName });
    }
    if (path === "/api/v1/tenants/tenant/currency") {
      if (request.method() === "PUT") state.currencyPuts += 1;
      return json(route, { currency: "EGP" });
    }
    if (path === "/api/v1/tenants/tenant/timezone") return json(route, { timezone: null });
    if (path === "/api/v1/ai/agents" || path === "/api/v1/ai/agent-kinds") return json(route, []);
    if (path === "/api/v1/ai/approvals") return json(route, { items: [], truncated: false });
    if (path === "/api/v1/ai/usage/summary") return json(route, { totals: { tokens_in: 0, tokens_out: 0 } });
    return json(route, {});
  });
  return state;
}

const sidebar = (page) => page.locator("#rs-settings-sidebar");

// The settings redesign split the old combined page for good: the person lives at
// /settings/account ("My details"), the shop at /settings/shop, and /settings itself
// lands on the shop. These tests follow that map instead of the retired
// profile/workspace addresses and testids.
test("the profile is the person: picture, name and email, and nothing about the shop", async ({ page }) => {
  await setup(page);
  await page.goto("/settings/account");

  await expect(page.getByTestId("rd-account-name")).toHaveValue("Merchant");
  await expect(page.getByText("owner@example.com")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add profile picture" })).toBeVisible();

  // the shop's regional settings and the assistant's dialect do not live here
  await expect(page.getByRole("heading", { name: "Regional settings" })).toHaveCount(0);
  await expect(page.getByTestId("dialect-select")).toHaveCount(0);

  // the shop's name is not a personal setting either: neither name field is here
  await expect(page.getByRole("textbox", { name: "Shop name" })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Business name in the system" })).toHaveCount(0);

  // the person's own language preference is here, and it really switches the app
  const language = page.getByTestId("rd-account-language");
  await expect(language).toHaveValue("en");
  await language.selectOption("ar");
  await expect(page.getByRole("heading", { level: 1, name: "بياناتي" })).toBeVisible();
});

test("a renamed profile saves once, and the page shows what the server stored", async ({ page }) => {
  const state = await setup(page);
  await page.goto("/settings/account");

  const input = page.getByTestId("rd-account-name");
  const save = page.getByTestId("rd-account-name-save");

  // nothing to save until the name actually changes
  await expect(save).toBeDisabled();

  await input.fill("  New   Name  ");
  await expect(save).toBeEnabled();
  await save.click();

  await expect(page.getByTestId("profile-name-message")).toHaveText("Name saved.");
  expect(state.namePuts).toEqual([{ full_name: "  New   Name  " }]);
  // the whitespace the server collapsed comes back to the field, so the screen never claims a
  // value that is not stored
  await expect(input).toHaveValue("New Name");
  await expect(save).toBeDisabled();
});

test("uploading a picture from the profile writes the avatar and confirms", async ({ page }) => {
  const state = await setup(page);
  await page.goto("/settings/account");

  await page.locator('input[type="file"]').setInputFiles({
    name: "me.png",
    mimeType: "image/png",
    buffer: PNG,
  });

  await expect.poll(() => state.avatarPuts).toBe(1);
  await expect(page.getByText("Profile picture updated.")).toBeVisible();
});

test("the shop page owns the shop's name and currency — and not the person", async ({ page }) => {
  const state = await setup(page);
  await page.goto("/settings/shop");

  const input = page.getByRole("textbox", { name: "Business name in the system" });
  await expect(input).toHaveValue("Shop");
  await expect(page.getByRole("combobox", { name: /Currency/ })).toBeVisible();
  // the person's own name is not editable here, and neither is the assistant's dialect
  await expect(page.getByTestId("rd-account-name")).toHaveCount(0);
  await expect(page.getByTestId("dialect-select")).toHaveCount(0);

  // the tenant name saves on blur; there is no separate save button to hunt for
  await input.fill("Fihrist Store");
  await input.blur();

  await expect(page.getByText(/Saved — the new name/)).toBeVisible();
  // the shop is renamed through the tenant, never through the user
  expect(state.tenantNamePuts).toEqual([{ name: "Fihrist Store" }]);
  expect(state.namePuts).toEqual([]);
  await expect(input).toHaveValue("Fihrist Store");
});

test("the settings sidebar is one item per area, and every section is reachable", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/settings/account");

  // One sidebar item per settings area (no groups, no "advanced" bucket), in order.
  // The expected address comes from the link the sidebar rendered, never from a list
  // kept here beyond the labels: comparing the sidebar's own answer with where the
  // click actually lands is what catches the router disagreeing with the sidebar.
  const areas = [
    "Shop & branches",
    "Staff & cashier",
    "Receipt & tax",
    "Returns & discounts",
    "Channels & messages",
    "Agent",
    "Notifications",
    "Plan & billing",
    "E-invoicing",
    "Barcode & devices",
    "Security",
  ];
  for (const label of areas) {
    const link = sidebar(page).getByRole("link", { name: label, exact: true });
    const declared = await link.getAttribute("href");
    expect(declared, `${label} is in the sidebar with an address`).toMatch(/^\/settings\/[a-z-]+$/);
    await link.click();
    await expect(page).toHaveURL(new RegExp(`${declared.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  }

  // The account itself is the profile chip pinned under the sidebar, not a nav item.
  await page.getByRole("link", { name: /My account/ }).click();
  await expect(page).toHaveURL(/\/settings\/account$/);

  // The old combined team screen is not a second front door: it forwards to staff.
  await page.goto("/settings/members");
  await expect(page).toHaveURL(/\/settings\/staff$/);
});

test("Arabic: the profile and the shop speak Arabic", async ({ page }) => {
  await setup(page, { lang: "ar" });
  await page.goto("/settings/account");

  await expect(page.getByRole("heading", { level: 1, name: "بياناتي" })).toBeVisible();
  await expect(page.getByRole("button", { name: "إضافة صورة شخصية" })).toBeVisible();

  await page.goto("/settings/shop");
  await expect(page.getByRole("textbox", { name: "اسم النشاط في النظام" })).toHaveValue("Shop");
});

test("mobile: neither page scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page);

  for (const path of ["/settings/account", "/settings/shop"]) {
    await page.goto(path);
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `${path} must fit 390px`).toBeLessThanOrEqual(1);
  }
});
