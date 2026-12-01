import { expect, test } from "@playwright/test";

// البطاقة في الداشبورد بتعدّ المقاسات اللي قاربت على النفاد، والرابط لازم يفتح القايمة اللي
// العدّاد بيتكلم عنها. الاختبار بيقيس السلوك الحقيقي: الضغط على البطاقة بيعمل طلب مخزون
// بحالة low، مش مجرد إن الرابط شكله صح.
const BASE = "http://127.0.0.1:4173";

test("the low-stock card opens the inventory list filtered to the low sizes", async ({ page }) => {
  const stockRequests = [];
  await page.context().addCookies([{ name: "csrf_token", value: "test", url: BASE }]);
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/api/v1", "");
    if (path === "/auth/me") {
      return route.fulfill({
        json: {
          id: "u1",
          email: "owner@example.com",
          full_name: "Owner",
          is_active: true,
          tenants: [{ id: "t1", name: "Shop", role_code: "owner" }],
        },
      });
    }
    if (path === "/pos/stock") {
      stockRequests.push(url.searchParams.get("status") ?? "");
      return route.fulfill({ json: { rows: [], total: 0 } });
    }
    if (path === "/analytics/dashboard") {
      return route.fulfill({
        json: {
          revenue_today: "0",
          orders_today: 0,
          low_stock_count: 3,
          out_of_stock_count: 1,
          active_products: 12,
        },
      });
    }
    return route.fulfill({ json: [] });
  });

  await page.goto(`${BASE}/dashboard`);
  const lowCard = page.locator('[data-testid="apparel-inventory-low"]').locator("xpath=..");
  await expect(lowCard).toBeVisible({ timeout: 15000 });

  await lowCard.click();
  await page.waitForURL(/status=low/, { timeout: 15000 });
  await expect.poll(() => stockRequests.includes("low"), { timeout: 15000 }).toBe(true);
});
