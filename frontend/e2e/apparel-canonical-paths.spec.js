import { expect, test } from "@playwright/test";

// المسار القانوني للتطبيق هو /apparel. البوابة التي تقرر إن الرابط ده شاشة متجر ولا صفحة
// موقع تسويقي كانت قائمة مكتوبة بالإيد في PathRouter ومنسية منها /apparel، فكل شاشة
// (/apparel/expenses، /apparel/suppliers...) كان بيرد عليها راوتر الموقع بـ404.
// الاختبار ده بيفتح كل شاشة على مسارها القانوني في متصفح حقيقي.
// يحتاج نسخة معاينة: VITE_CASHIER_PREVIEW=1 vite build --outDir dist-preview
const PREVIEW = process.env.CASHIER_PREVIEW_URL;

const SCREENS = [
  "pos", "expenses", "suppliers", "returns", "reports", "shifts", "purchases",
  "labels", "activity-log", "supplier-returns", "exchanges", "products", "inventory",
];

async function noBackend(page) {
  await page.route("**/api/**", (r) => r.fulfill({ status: 404, body: "{}" }));
  await page.route("**/auth/**", (r) => r.fulfill({ status: 404, body: "{}" }));
}

test("every shop screen opens on its canonical /apparel address", async ({ page }) => {
  test.skip(!PREVIEW, "CASHIER_PREVIEW_URL not set");
  await noBackend(page);
  for (const screen of SCREENS) {
    await page.goto(`${PREVIEW}/apparel/${screen}`, { waitUntil: "networkidle" });
    const body = await page.locator("body").innerText();
    expect(body, `/apparel/${screen} answered with the marketing not-found page`).not.toMatch(
      /Page not found|هذه الصفحة غير موجودة/,
    );
    await expect(page.locator(".cashier-root"), `/apparel/${screen} did not mount the till`).toBeVisible();
  }
});

test("the legacy /cashier addresses keep working", async ({ page }) => {
  test.skip(!PREVIEW, "CASHIER_PREVIEW_URL not set");
  await noBackend(page);
  for (const screen of ["pos", "expenses", "suppliers"]) {
    await page.goto(`${PREVIEW}/cashier/${screen}`, { waitUntil: "networkidle" });
    await expect(page.locator(".cashier-root"), `/cashier/${screen} broke`).toBeVisible();
  }
});
