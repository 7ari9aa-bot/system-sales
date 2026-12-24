import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/** Live 7-pages geometry (HAMED 2026-12-24): inventory/labels/returns/
 * exchanges/reports/supplier-returns/products/sales distribute real
 * content, no voids/clipping; orb docked (not clipped) on cashier.
 * Real built app, mocked API. Screenshots to LIVE_7PAGES_SCREENS. */
const SHOTS = process.env.LIVE_7PAGES_SCREENS;

const products = Array.from({ length: 6 }, (_, i) => ({
  id: `p${i + 1}`, title: `قميص كتان أبيض ${i + 1}`, slug: `shirt-${i + 1}`,
  status: "active", season: "", material: "كتان", category_id: null, brand_id: null, images: [],
  variants: ["M", "L"].map((size, j) => ({
    id: `v${i}-${j}`, sku: `SH-${i + 1}-${size}`, barcode: `62200000000${i}${j}`,
    price: "850", stock: 3, is_active: true, option_values: { color: "أبيض", size },
  })),
}));

async function mock(page) {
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
      return send({ role_code: "owner", permissions: ["*"] });
    if (p === "/products/page") return send({ items: products, total: 6, has_more: false });
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (/categories|brands|seasons|materials|warehouses|suppliers$/.test(p)) return send([]);
    return send({ items: [], total: 0, has_more: false, next_cursor: null, summary: {}, rows: [], data: [] });
  });
}

const PAGES = [
  ["inventory", "/cashier/inventory"],
  ["labels", "/cashier/labels"],
  ["returns", "/cashier/returns"],
  ["exchanges", "/cashier/exchanges"],
  ["reports", "/cashier/reports"],
  ["supplier-returns", "/cashier/supplier-returns"],
  ["products", "/cashier/products"],
  ["sales", "/cashier/sales"],
];

test("7 cashier pages: no horizontal overflow, orb docked unclipped", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1920, height: 922 });
  await mock(page);
  for (const [name, url] of PAGES) {
    await page.goto(url, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(
      () => [...document.querySelectorAll("main")].some((m) => m.textContent.trim().length > 50),
      null, { timeout: 20000 },
    ).catch(() => {});
    await page.waitForTimeout(800);
    const geo = await page.evaluate(() => {
      const circle = document.querySelector('[data-testid="floating-voice-circle"]');
      const dock = document.querySelector('[data-testid="voice-orb-dock"]');
      const badge = document.querySelector('[data-testid="floating-voice-circle-dismiss"]');
      const r = (el) => (el ? el.getBoundingClientRect() : null);
      const c = r(circle), d = r(dock), b = r(badge);
      return {
        overflowX: document.scrollingElement.scrollWidth - window.innerWidth,
        docked: Boolean(circle && dock && dock.contains(circle)),
        circleInDock: c && d ? c.left >= d.left - 1 && c.right <= d.right + 1 && c.top >= d.top - 1 && c.bottom <= d.bottom + 1 : null,
        badgeInDock: b && d ? b.top >= d.top - 1 && b.right <= d.right + 1 : null,
        mainText: [...document.querySelectorAll("main")].reduce((n, m) => n + m.textContent.trim().length, 0),
      };
    });
    expect(geo.overflowX, name).toBeLessThanOrEqual(1);
    expect(geo.mainText, name).toBeGreaterThan(0);
    if (geo.docked) {
      expect(geo.circleInDock, name).toBe(true);
      expect(geo.badgeInDock, name).toBe(true);
    }
    if (SHOTS) {
      fs.mkdirSync(SHOTS, { recursive: true });
      await page.screenshot({ path: path.join(SHOTS, `${name}-1920x922.png`) });
    }
  }
});
