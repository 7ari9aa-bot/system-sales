import { expect, test } from "@playwright/test";

// دورة حياة المنتج من الموبايل: من قايمة المخزون على 390px، صاحب المحل يفتح منتج، يغيّر سعر
// مقاس، يصحّح رصيده، ويؤرشف المنتج — بنفس مسارات الديسكتوب بالحرف (PATCH /variants/{id}،
// POST /inventory/movements، POST /products/{id}/archive)، مش بمسار جديد للموبايل.
const BASE = "http://127.0.0.1:4173";

const rows = [
  {
    variant_id: "v1",
    product_id: "p1",
    product_title: "قميص كتان",
    sku: "A-1",
    barcode: "1001",
    options: { color: "أسود", size: "M" },
    on_hand: 3,
    reorder_level: 2,
    status: "low",
    price: "250.00",
    category: "قمصان",
  },
];

async function openShop(page) {
  const calls = [];
  await page.context().addCookies([{ name: "csrf_token", value: "test", url: BASE }]);
  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/v1", "");
    if (path !== "/pos/stock" && path !== "/pos/stock/summary" && path !== "/auth/me") {
      calls.push({ method: req.method(), path, body: req.postData() ? JSON.parse(req.postData()) : null });
    }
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
    if (path === "/pos/stock") return route.fulfill({ json: rows });
    if (path === "/pos/stock/summary") {
      return route.fulfill({ json: { variants: 1, pieces: 3, low: 1, out: 0, value_cost: "0", value_retail: "0" } });
    }
    if (path === "/warehouses") return route.fulfill({ json: [{ id: "w1", name: "المخزن", is_active: true }] });
    return route.fulfill({ json: {} });
  });
  await page.goto(`${BASE}/cashier/inventory`);
  return calls;
}

// Spec بيتقفل بلا آثار: حالته حتمية (كل الطلبات مزيّفة)، وكتابة الـtrace بالتوازي مع spec تاني
// في نفس مجلد test-results بتوقع ENOENT وقت قفل الـcontext فتفشّل اختبار سليم.
test.use({ viewport: { width: 390, height: 844 }, trace: "off", screenshot: "off" });

test("the phone edits a size price, fixes its stock and archives the product", async ({ page }) => {
  const calls = await openShop(page);

  // البطاقات هي اللي بتفتح على الموبايل، مش جدول 620px محتاج تمرير أفقي.
  const card = page.locator("button:has-text('قميص كتان')").first();
  await expect(card).toBeVisible({ timeout: 15000 });
  await card.click();

  const quick = page.locator("[data-testid=quick-edit]");
  await expect(quick).toBeVisible();

  // سعر جديد + رصيد جديد لنفس المقاس، وبعدين حفظ واحد.
  await quick.getByLabel("سعر أسود / M").fill("275");
  await quick.getByLabel("رصيد أسود / M").fill("7");
  await quick.getByRole("button", { name: /حفظ التعديلات/ }).click();

  await expect.poll(() => calls.some((c) => c.method === "PATCH" && c.path === "/variants/v1"), { timeout: 15000 }).toBe(true);
  const price = calls.find((c) => c.method === "PATCH" && c.path === "/variants/v1");
  expect(Number(price.body.price)).toBe(275);

  // الرصيد حركة مخزون «adjust» بتضع الرصيد على 7، مش تزوّد 7.
  await expect.poll(() => calls.some((c) => c.method === "POST" && c.path === "/inventory/movements"), { timeout: 15000 }).toBe(true);
  const move = calls.find((c) => c.method === "POST" && c.path === "/inventory/movements");
  expect(move.body).toMatchObject({ variant_id: "v1", warehouse_id: "w1", direction: "adjust", quantity: 7 });

  // الأرشفة من نفس الشاشة، مع تأكيد قبل التنفيذ.
  await page.getByRole("button", { name: /أرشفة المنتج/ }).click();
  await page.getByRole("button", { name: /تأكيد الأرشفة/ }).click();
  await expect.poll(() => calls.some((c) => c.method === "POST" && c.path === "/products/p1/archive"), { timeout: 15000 }).toBe(true);
});

test("a stock of zero is reached with an out, since the server refuses a zero adjust", async ({ page }) => {
  const calls = await openShop(page);
  await page.locator("button:has-text('قميص كتان')").first().click();
  const quick = page.locator("[data-testid=quick-edit]");
  await quick.getByLabel("رصيد أسود / M").fill("0");
  await quick.getByRole("button", { name: /حفظ التعديلات/ }).click();

  await expect.poll(() => calls.some((c) => c.path === "/inventory/movements"), { timeout: 15000 }).toBe(true);
  const move = calls.find((c) => c.path === "/inventory/movements");
  expect(move.body).toMatchObject({ direction: "out", quantity: 3 });
});
