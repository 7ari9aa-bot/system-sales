import { expect, test } from "@playwright/test";

// UI contract: only HTTP transport is mocked. The return/exchange policy
// keys live on their own page (/settings/returns) since the settings split,
// as hand-built rows that autosave one key at a time through
// POST /settings/bulk — there is no engine-drawn tab and no Save button.
const eff = (key, value) => ({ key, value, scope: "tenant", is_default: false, is_inherited: false });
const EFFECTIVE = {
  "pos.return_max_days": eff("pos.return_max_days", 30),
  "pos.exchange_max_days": eff("pos.exchange_max_days", 0),
  "pos.return_restock_default": eff("pos.return_restock_default", true),
  "pos.refund_cash_only": eff("pos.refund_cash_only", false),
  "pos.return_reasons": eff("pos.return_reasons", ["size", "defect"]),
};
const json = (route, data, status = 200) => route.fulfill({ status, json: data });

async function setup(page, { onBulk, effective } = {}) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(process.env.BASE_URL || "http://127.0.0.1:4173").origin }]);
  await page.addInitScript((l) => localStorage.setItem("salesos.lang", l), "ar");
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/v1/auth/me") return json(route, { id: "u", email: "t@e.com", full_name: "T", is_active: true, tenants: [{ id: "tenant", name: "Shop", role_code: "owner" }] });
    if (path === "/api/v1/settings/effective") return json(route, { ...EFFECTIVE, ...effective });
    if (path === "/api/v1/settings/bulk") return onBulk ? onBulk(route) : json(route, []);
    if (path === "/api/v1/ai/store-policies") return json(route, { items: [] });
    return json(route, []);
  });
  await page.goto("/settings/returns");
}

test("shows the enforced return settings with the page's own wording", async ({ page }) => {
  await setup(page);
  await expect(page.locator("#return-days")).toContainText("30");
  await expect(page.getByText("بعد هذه المدة يُرفض المرتجع عند الكاشير")).toBeVisible();
  await expect(page.getByRole("button", { name: "حذف سبب المقاس" })).toBeVisible();
  await expect(page.getByRole("button", { name: "حذف سبب عيب في القطعة" })).toBeVisible();
  // a key nothing enforces is not parked on the page as a dead control
  await expect(page.getByText("إعداد غير مربوط")).toHaveCount(0);
});

test("each change autosaves only its own key; nothing offers a save button", async ({ page }) => {
  const sent = [];
  await setup(page, { onBulk: (route) => { sent.push(route.request().postDataJSON()); return json(route, []); } });
  await expect(page.locator("#return-days")).toContainText("30");
  await expect(page.getByRole("button", { name: "حفظ", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "إنقاص المرتجع خلال كم يومًا؟" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toEqual({ scope: "tenant", settings: { "pos.return_max_days": 29 } });
  await expect(page.getByText("✓ تم الحفظ")).toBeVisible();
});

test("the stepper stops at the server's own bounds instead of inventing its own", async ({ page }) => {
  await setup(page);
  const dec = page.getByRole("button", { name: "إنقاص المرتجع خلال كم يومًا؟" });
  const inc = page.getByRole("button", { name: "زيادة المرتجع خلال كم يومًا؟" });
  await expect(page.locator("#return-days")).toContainText("30");
  await expect(dec).toBeEnabled();
  await expect(inc).toBeEnabled();
  // exchange window sits at its 0 bound ("same as the return window"):
  // decreasing further is refused by the control itself
  await expect(page.getByRole("button", { name: "إنقاص التبديل خلال كم يوم؟" })).toBeDisabled();
});

test("the return window stops at its 365-day upper bound", async ({ page }) => {
  const sent = [];
  await setup(page, {
    effective: { "pos.return_max_days": eff("pos.return_max_days", 365) },
    onBulk: (route) => { sent.push(route.request().postDataJSON()); return json(route, []); },
  });
  await expect(page.locator("#return-days")).toContainText("365");
  // at the bound the increase control itself refuses — no 366 is offered
  // and nothing is sent for the server to reject
  await expect(page.getByRole("button", { name: "زيادة المرتجع خلال كم يومًا؟" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "إنقاص المرتجع خلال كم يومًا؟" })).toBeEnabled();
  expect(sent).toEqual([]);
});

test("deleting a return reason is pressed and saved, not just shown", async ({ page }) => {
  const sent = [];
  await setup(page, { onBulk: (route) => { sent.push(route.request().postDataJSON()); return json(route, []); } });
  await expect(page.getByRole("button", { name: "حذف سبب المقاس" })).toBeVisible();
  await page.getByRole("button", { name: "حذف سبب المقاس" }).click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).toEqual({ scope: "tenant", settings: { "pos.return_reasons": ["defect"] } });
  await expect(page.getByRole("button", { name: "حذف سبب المقاس" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "حذف سبب عيب في القطعة" })).toBeVisible();
  await expect(page.getByText("✓ تم الحفظ")).toBeVisible();
});

test("a refusal from the server is shown, not reported as saved", async ({ page }) => {
  await setup(page, { onBulk: (route) => json(route, { detail: "missing permission: settings:write" }, 403) });
  await expect(page.locator("#return-days")).toContainText("30");
  await page.getByRole("button", { name: "إنقاص المرتجع خلال كم يومًا؟" }).click();
  await expect(page.getByText("تم الحفظ")).toHaveCount(0);
  // the server's own words, not a friendly rewrite that hides which permission is missing
  await expect(page.locator("main").getByRole("alert").filter({ hasText: "missing permission: settings:write" })).toBeVisible();
});

test("a switch is visibly on or off: this page is outside the cashier theme, so a missing colour would make both look the same", async ({ page }) => {
  await setup(page);
  const sw = page.getByRole("switch", { name: "القطعة المرتجعة ترجع للرف افتراضياً" });
  const fill = () => sw.evaluate((el) => getComputedStyle(el).backgroundColor);
  await expect(sw).toHaveAttribute("data-state", "checked");
  const on = await fill();
  expect(on, "an on switch must have a fill").not.toBe("rgba(0, 0, 0, 0)");
  await sw.click();
  await expect(sw).toHaveAttribute("data-state", "unchecked");
  // the switch animates its colour, so read it once the transition has settled
  await page.waitForTimeout(300);
  const off = await fill();
  expect(off, "an off switch must have a fill").not.toBe("rgba(0, 0, 0, 0)");
  expect(off, "on and off must not look the same").not.toBe(on);
});
