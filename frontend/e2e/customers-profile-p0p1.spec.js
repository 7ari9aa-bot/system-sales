import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Customers P0 + items 7/9 (2026-12-25): a staff member without
 * pii:read opens the profile and sees contact details HIDDEN (never
 * "no phone"), consent switches fail closed when their fetch fails,
 * and "load older orders" appends the next offset page while staying
 * on the orders tab, with the returns total named.
 * Screenshots (1920x922) go to CUSTOMERS_SCREENS when set.
 */
const SHOTS = process.env.CUSTOMERS_SCREENS;

const CUSTOMER = {
  id: "c1", name: "أحمد سمير", phone: null, email: null, pii_redacted: true,
  lifetime_value: "13000", is_blocked: false, is_archived: false,
  created_at: "2026-12-01T00:00:00Z", account_balance: "0",
  sizes: ["XL"], channels: ["whatsapp"],
  last_purchase_at: "2026-12-24T10:00:00Z", orders_count: 130, tags: [],
};
const SUMMARY = {
  total: 1, active: 1, blocked: 0, vip: 0, has_phone: 1,
  total_lifetime_value: "13000", average_lifetime_value: "13000",
  vip_threshold: "1000", archived: 0, debtors: 0, overdue: 0,
  loyal: 1, at_risk: 0, lapsed: 0, deposits: 0, due_7_days: 0,
};
const order = (n) => ({
  id: `o${n}`, number: `POS-${n}`, status: "paid", grand_total: "100",
  created_at: "2026-12-20T10:00:00Z",
});
const ret = (n) => ({
  id: `r${n}`, number: `POS-RET-${n}`, order_number: `POS-${n}`,
  amount: "50", created_at: "2026-12-21T10:00:00Z",
});
const record = (orders, returns) => ({
  customer: {
    id: "c1", name: "أحمد سمير", phone: null, email: null,
    pii_redacted: true, account_balance: "0", extra: {},
    lifetime_value: "13000", is_blocked: false,
    created_at: "2026-12-01T00:00:00Z",
  },
  orders, returns, timeline: [], identities: [{ id: "i1", channel: "whatsapp", external_id: null }],
  tags: [], notes: [], addresses: [],
  preferences: { sizes: ["XL"], colors: [] }, last_items: [], merge_pending: 0,
  payments: { orders_total: "13000", refunded_total: "150" },
  stats: { orders_total: 130, returns_total: 3, last_order_at: "2026-12-24T10:00:00Z" },
});

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
}

test("redacted profile, consent fail-closed, load older stays on tab", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 922 });
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
    localStorage.setItem("fihrist:last-app-id", "app1");
  });
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1", "");
    const send = (json) => route.fulfill({ json });
    if (p === "/auth/me")
      return send({
        id: "u1", email: "s@shop.com", full_name: "موظف", is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "staff" }],
        tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "staff", vertical: "apparel" }],
      });
    if (p === "/roles/me")
      return send({ role_code: "staff", permissions: ["customers:read", "customers:write"] });
    if (p === "/customers") return send({ items: [CUSTOMER], next_cursor: null, summary: SUMMARY });
    if (p === "/customers/c1/360") {
      const offset = Number(url.searchParams.get("orders_offset") || 0);
      if (offset === 50)
        return send(record(
          Array.from({ length: 50 }, (_, i) => order(80 - i)),
          [ret(1)],
        ));
      return send(record(
        Array.from({ length: 50 }, (_, i) => order(130 - i)),
        [ret(3), ret(2)],
      ));
    }
    if (p === "/privacy/consents")
      return route.fulfill({ status: 500, json: { detail: "تعذر تحميل الموافقات" } });
    if (p.includes("/realtime/"))
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });

  await page.goto("/customers", { waitUntil: "domcontentloaded" });
  await page.locator("main table").getByRole("button", { name: /فتح سجل أحمد سمير/ }).click();

  // P0: hidden, not absent; notes/addresses hidden too.
  await expect(page.getByText(/بيانات التواصل مخفية/).first()).toBeVisible();
  await expect(page.getByText("بدون رقم هاتف")).toHaveCount(0);
  await expect(page.getByText(/الملاحظات الداخلية مخفية/)).toBeVisible();
  await expect(page.getByText(/العناوين مخفية/)).toBeVisible();

  // Item 9: consent fetch failed -> switches disabled + honest error.
  await expect(page.getByText(/غير معروف/).first()).toBeVisible();
  const switches = page.getByRole("switch");
  await expect(switches).toHaveCount(4);
  for (let i = 0; i < 4; i += 1) await expect(switches.nth(i)).toBeDisabled();
  await shot(page, "customers-profile-redacted");

  // Item 7: load older appends by offset, stays on the orders tab.
  await page.getByRole("tab", { name: /الطلبات/ }).click();
  await expect(page.getByText("#POS-130")).toBeVisible();
  await expect(page.getByText(/المرتجعات \(3\) — معروض 2/)).toBeVisible();
  await page.getByRole("button", { name: "تحميل طلبات أقدم" }).click();
  await expect(page.getByText("#POS-80")).toBeVisible();
  await expect(page.getByText("#POS-130")).toBeVisible();
  await expect(page.getByRole("tab", { name: /الطلبات/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText(/الطلبات \(130\) — معروض 100/)).toBeVisible();
  const overflowX = await page.evaluate(
    () => document.scrollingElement.scrollWidth - window.innerWidth,
  );
  expect(overflowX).toBeLessThanOrEqual(1);
  await shot(page, "customers-profile-orders-older");
});
