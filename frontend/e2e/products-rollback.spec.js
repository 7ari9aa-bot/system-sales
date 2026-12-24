import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/** Products rollback (HAMED 2026-12-25): the page is back to its
 *  pre-void-fix shape — original PageHero catalog on the muted
 *  canvas, voice gutter reserved, no sidebar orb dock. */
const SHOTS = process.env.PRODUCTS_ROLLBACK_SCREENS;

const products = Array.from({ length: 6 }, (_, i) => ({
  id: `p${i + 1}`,
  title: `طقم بيبي قطعتين ${i + 1}`,
  slug: `set-${i + 1}`,
  status: "active",
  season: "",
  material: "قطن",
  category_id: null,
  brand_id: null,
  images: [],
  variants: ["3M", "6M", "12M"].map((size, j) => ({
    id: `v${i}-${j}`,
    sku: `FB-00${i + 1}-${size}`,
    barcode: `62200000000${i}${j}`,
    price: "425",
    stock: 4,
    is_active: true,
    option_values: { color: "وردي", size },
  })),
}));

test("products page is the original hero catalog, no orb dock", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 922 });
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
      return send({ role_code: "owner", permissions: ["products:read", "products:write", "settings:read", "billing:read"] });
    if (p === "/products/page") return send({ items: products, total: 6, has_more: false });
    if (p.includes("/realtime/")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (p.includes("categories") || p.includes("brands") || p.includes("seasons")) return send([]);
    return send({});
  });

  await page.goto("/cashier/products", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("طقم بيبي قطعتين 1")).toBeVisible();
  // No sidebar dock on products; the legacy floating circle is back.
  await expect(page.getByTestId("voice-orb-dock")).toHaveCount(0);
  const geo = await page.evaluate(() => {
    const main = document.querySelector("main");
    const cs = getComputedStyle(main);
    return { paddingRight: cs.paddingRight, paddingBottom: cs.paddingBottom };
  });
  expect(geo.paddingRight).toBe("96px");
  expect(geo.paddingBottom).toBe("112px");
  if (SHOTS) {
    fs.mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: path.join(SHOTS, "products-1920x922.png") });
  }
});
