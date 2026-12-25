import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Homepage chart comfort + distinct card drawers (HAMED 2026-12-25):
 * the hourly chart takes real space in its wide card (never a flat
 * strip), and every card opens a drawer shaped by its own work —
 * not one generic label/value profile repeated. Screenshots to
 * HOME_CHART_SCREENS when set.
 */
const SHOTS = process.env.HOME_CHART_SCREENS;

const hourly = Array.from({ length: 24 }, (_, hour) => ({
  hour,
  gross: String(hour * 4000),
  refunded: "0",
  net: String(hour < 9 ? 0 : (hour - 8) * 12000),
  orders: hour < 9 ? 0 : hour * 9,
}));

function payload(populated) {
  return {
    as_of: "2026-12-25T15:20:00Z", timezone: "Africa/Cairo", currency: "EGP",
    business_date: "2026-12-25", first_day: false,
    today: populated
      ? { gross: "1410000", refunded: "86000", net: "1284951", orders: 1842, aov: "697", previous_same_time_net: "1367000", delta_pct: -6, hourly,
          channels: [{ channel: "pos", orders: 1197, net: "900000" }, { channel: "whatsapp", orders: 294, net: "200000" }, { channel: "instagram", orders: 203, net: "120000" }] }
      : { gross: "0", refunded: "0", net: "0", orders: 0, aov: "0", previous_same_time_net: "0", delta_pct: null, hourly: [], channels: [] },
    shift: { open_count: 1, sessions: [{ id: "s1", opened_at: "2026-12-25T12:57:00Z", opening_float: "5000", cashier_name: "محمود عبد الفتاح", register_name: "الكاشير الرئيسي" }], cash_in: "176200", cash_out: "52800" },
    dues: {
      supplier: { total: "294000", overdue: "50000", documents: [{ id: "d1", number: "INV-9", supplier_name: "شركة النيل للملابس", balance: "294000", due_date: "2026-12-20", days_overdue: 5 }] },
      customer: { total_owed: "120000", overdue_amount: "0", due_next_7_days: "86300", items: [{ customer_id: "c1", customer_name: "أحمد سمير", remaining: "86300", due_date: "2026-12-27", overdue: false }] },
    },
    sizes: { low: 1, out: 1, rows: [
      { variant_id: "v1", product_name: "هودي أسود", size: "L", color: "أسود", on_hand: 0, sold_7d: 21, revenue_7d: "42000", incoming: 40, status: "out" },
      { variant_id: "v2", product_name: "جاكيت جينز", size: "M", color: "أزرق", on_hand: 3, sold_7d: 14, revenue_7d: "38000", incoming: 0, status: "low" },
    ] },
    incoming: { total_pieces: 300, orders: [{ id: "o1", supplier_name: "مصنع السلام", number: "PO-4", expected_at: "2026-12-28", received_pieces: 120, pieces: 300, total: "450000", status: "partial" }] },
    timeline: [
      { at: "2026-12-25T14:57:00Z", kind: "shift_open", label: "محمود", amount: null },
      { at: "2026-12-25T15:05:00Z", kind: "sale", label: "فاتورة 1042", amount: "2400" },
      { at: "2026-12-25T15:12:00Z", kind: "refund", label: "فاتورة 1040", amount: "850" },
    ],
  };
}

async function mock(page, populated) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
    localStorage.setItem("fihrist:last-app-id", "app1");
  });
  await page.route("**/api/v1/**", (route) => {
    const p = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const send = (json) => route.fulfill({ json });
    if (p === "/auth/me")
      return send({ id: "u1", email: "o@shop.com", full_name: "حامد", is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "المحل", vertical: "apparel", role_code: "owner" }],
        tenants: [{ id: "t1", name: "المحل", slug: "shop", role_code: "owner", vertical: "apparel" }] });
    if (p === "/roles/me") return send({ role_code: "owner", permissions: ["settings:read", "billing:read"] });
    if (p === "/analytics/homepage") return send(payload(populated));
    if (p === "/ai/usage/summary") return send({ days: 24, totals: { cost: "0.86", tokens_in: 1641696, tokens_out: 18034 } });
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    return send({});
  });
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
}

test("chart takes comfortable space; each drawer has its own shape", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page, true);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("homepage-command-centre")).toBeVisible();

  const chartBox = await page.locator(".hp-chart-card .hp-chart-wrap svg").boundingBox();
  expect(chartBox.height).toBeGreaterThan(200);
  expect(chartBox.width).toBeGreaterThan(1000);
  await shot(page, "home-populated");

  const drawers = [
    ["net", /صافي مبيعات اليوم/, ".hp-d-net-hero"],
    ["shift", /الوردية والخزنة/, ".hp-d-session"],
    ["chart", /مبيعات اليوم بالساعة/, ".hp-d-hours"],
    ["sizes", /المقاسات اللي بتتحرك/, ".hp-d-stock"],
    ["dues", /المستحقات القريبة/, ".hp-d-dues section"],
    ["incoming", /الوارد القادم/, ".hp-d-progress"],
    ["channels", /الكاشير والقنوات اليوم/, ".hp-d-channel"],
    ["timeline", /خط اليوم/, ".hp-d-timeline li"],
    ["assistant", /المساعد والتسويق/, ".hp-d-tokens"],
  ];
  for (const [name, label, selector] of drawers) {
    await page.getByRole("button", { name: label }).first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.locator(selector).first()).toBeVisible();
    await expect(dialog.locator(".hp-facts")).toHaveCount(0);
    await page.waitForTimeout(350);
    await shot(page, `drawer-${name}`);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  }
});

test("all-zero chart still takes comfortable space", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page, false);
  await page.goto("/dashboard", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("homepage-command-centre")).toBeVisible();
  const chartBox = await page.locator(".hp-chart-card .hp-chart-wrap svg").boundingBox();
  expect(chartBox.height).toBeGreaterThan(150);
  await shot(page, "home-empty");
});
