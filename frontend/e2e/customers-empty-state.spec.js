import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Customers truly-empty vs populated (HAMED 2026-12-25): an empty book
 * is a compact honest empty state — single import/add actions, no
 * intro cards, no stretched void. Debt/deposit has NO main-surface
 * presence (uncommon in apparel shops): no money cards, no debt
 * filters/columns; the populated page shows purchases, recency,
 * sizes, channels and segment chips, every row visible.
 * Screenshots (1920x922) go to CUSTOMERS_SCREENS when set.
 */
const SHOTS = process.env.CUSTOMERS_SCREENS;

const customers = Array.from({ length: 5 }, (_, i) => ({
  id: `c${i + 1}`,
  name: `عميل ${i + 1}`,
  phone: `0100${i + 1}123456`,
  email: null,
  lifetime_value: "450",
  is_blocked: false,
  is_archived: false,
  created_at: "2026-12-01T00:00:00Z",
  account_balance: i === 0 ? "450" : "0",
  sizes: i === 0 ? ["XL", "L"] : ["M"],
  channels: i === 0 ? ["whatsapp"] : [],
  last_purchase_at: "2026-12-24T10:00:00Z",
  orders_count: 1,
  tags: [],
}));

const EMPTY_SUMMARY = {
  total: 0, active: 0, blocked: 0, vip: 0, has_phone: 0,
  total_lifetime_value: "0", average_lifetime_value: "0", vip_threshold: "1000",
  archived: 0, debtors: 0, overdue: 0, loyal: 0, at_risk: 0, lapsed: 0,
  deposits: 0, due_7_days: 0,
};
const FULL_SUMMARY = {
  total: 5, active: 5, blocked: 0, vip: 0, has_phone: 5,
  total_lifetime_value: "2250", average_lifetime_value: "450", vip_threshold: "1000",
  archived: 0, debtors: 1, overdue: 1, loyal: 2, at_risk: 0, lapsed: 0,
  deposits: 0, due_7_days: 0,
};

async function mock(page, state) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
    localStorage.setItem("fihrist:last-app-id", "app1");
  });
  await page.route("**/api/v1/**", (route) => {
    const p = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const send = (json) => route.fulfill({ json });
    if (p === "/auth/me")
      return send({
        id: "u1", email: "o@shop.com", full_name: "حامد", is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "owner" }],
        tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "owner", vertical: "apparel" }],
      });
    if (p === "/roles/me")
      return send({ role_code: "owner", permissions: ["customers:read", "customers:write"] });
    if (p === "/customers") {
      const segment = new URL(route.request().url()).searchParams.get("segment");
      const filteredOut = segment && segment !== "all";
      return send(state.empty
        ? { items: [], next_cursor: null, summary: EMPTY_SUMMARY }
        : { items: filteredOut ? [] : customers, next_cursor: null, summary: FULL_SUMMARY });
    }
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
}

test("customers truly empty is compact; populated has no debt surface", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 922 });
  const state = { empty: true };
  await mock(page, state);

  // Truly empty: compact card, one set of actions, no zero/intro cards.
  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("أول يوم: لا عملاء بعد")).toBeVisible();
  await expect(page.getByLabel("ملخص أموال العملاء")).toHaveCount(0);
  await expect(page.getByText("إجمالي الدين على العملاء")).toHaveCount(0);
  await expect(page.getByText("استورد من ملف")).toHaveCount(0);
  await expect(page.getByText("راجع قبل الاعتماد")).toHaveCount(0);
  await expect(page.getByText("ابدأ التحصيل")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /استيراد/ })).toHaveCount(1);
  await expect(page.getByRole("button", { name: /إضافة عميل/ })).toHaveCount(1);
  await expect(page.getByRole("button", { name: /تصدير/ })).toHaveCount(0);
  const empty = await page.evaluate(() => {
    const title = [...document.querySelectorAll("main h2")].find((el) => el.textContent.includes("لا عملاء بعد"));
    const card = title.parentElement.parentElement;
    const b = card.getBoundingClientRect();
    return {
      cardTop: Math.round(b.top),
      cardHeight: Math.round(b.height),
      cardBottom: Math.round(b.bottom),
      viewportHeight: window.innerHeight,
      overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
    };
  });
  console.log("customers-empty measurements", JSON.stringify(empty));
  expect(empty.cardHeight).toBeLessThanOrEqual(280);
  expect(empty.overflowX).toBeLessThanOrEqual(1);
  await shot(page, "customers-empty");

  // Populated: no debt cards/filters/columns, sizes+channels, rows visible.
  state.empty = false;
  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await expect(page.locator("main table tbody tr").first()).toBeVisible();
  await expect(page.getByLabel("ملخص أموال العملاء")).toHaveCount(0);
  await expect(page.getByText("إجمالي الدين على العملاء")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /عليه مبلغ/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /له عربون/ })).toHaveCount(0);
  await expect(page.getByText("مقاساته")).toBeVisible();
  await expect(page.locator("main table").getByText("XL").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /استيراد/ })).toHaveCount(1);
  await expect(page.getByRole("button", { name: /تصدير/ })).toHaveCount(1);
  const full = await page.evaluate(() => {
    const group = document.querySelector('[role="group"][aria-label="تصفية العملاء"]');
    const chips = [...group.querySelectorAll("button")];
    const rows = [...document.querySelectorAll("main table tbody tr")];
    return {
      chipCount: chips.length,
      chipsClipped: chips.filter((b) => b.scrollWidth > b.clientWidth + 1).length,
      rowCount: rows.length,
      rowsVisible: rows.filter((r) => { const b = r.getBoundingClientRect(); return b.top >= 0 && b.bottom <= window.innerHeight; }).length,
      panel: Boolean(document.querySelector('[aria-label="شغل العملاء"]')),
      overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
    };
  });
  console.log("customers-populated measurements", JSON.stringify(full));
  expect(full.chipCount).toBe(7);
  expect(full.chipsClipped).toBe(0);
  expect(full.rowCount).toBe(5);
  expect(full.rowsVisible).toBe(5);
  expect(full.panel).toBe(false);
  expect(full.overflowX).toBeLessThanOrEqual(1);
  await shot(page, "customers-populated");

  // Filtered-empty (منقطع = 0): directly on the page, no boxed
  // enclosure, no duplicated segment cards below (HAMED 2026-12-25).
  await page.getByRole("button", { name: /منقطع/ }).click();
  await expect(page.getByText(/لا يوجد عملاء في «منقطع»/)).toBeVisible();
  const filtered = await page.evaluate(() => {
    const title = [...document.querySelectorAll("main h2")].find((el) => el.textContent.includes("منقطع"));
    let boxed = false;
    for (let el = title; el && el.tagName !== "MAIN"; el = el.parentElement) {
      if ((el.className || "").includes("border-border")) boxed = true;
    }
    const wrap = title.parentElement.parentElement;
    return {
      boxed,
      height: Math.round(wrap.getBoundingClientRect().height),
      segmentCards: Boolean(document.querySelector(".sm\\:grid-cols-4")),
    };
  });
  console.log("customers-filtered-empty measurements", JSON.stringify(filtered));
  expect(filtered.boxed).toBe(false);
  expect(filtered.segmentCards).toBe(false);
  expect(filtered.height).toBeLessThanOrEqual(260);
  await shot(page, "customers-filtered-empty");
});
