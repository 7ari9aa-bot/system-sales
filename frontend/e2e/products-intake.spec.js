import { expect, test } from "@playwright/test";

// The phone intake, end to end on the real page: the catalog's add button opens it on a phone,
// a thumb-sized flow takes a name, a price and a size run, the review shows what will be saved,
// and the save posts the same payload shape the desktop form posts — one product, one key.
//
// The desktop form is the only way in on a phone today, and it is a colour-by-size grid with
// warehouse columns. This spec holds the replacement so it cannot quietly regress into it.

const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1366, height: 800 };

const PRODUCTS = {
  id: "44444444-4444-4444-8444-444444444444",
  name: "قميص كتان",
  status: "active",
};

async function mockShop(page) {
  const state = { posts: [], lastBody: null, headers: {}, uploads: [] };

  await page.context().addCookies([
    { name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" },
  ]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));

  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/v1", "");

    if (path === "/auth/me") {
      return route.fulfill({
        json: {
          id: "u",
          email: "ui@example.com",
          full_name: "Merchant",
          is_active: true,
          tenants: [{ id: "tenant", name: "Shop", role_code: "owner" }],
        },
      });
    }
    if (path === "/apparel/options") {
      return route.fulfill({
        json: {
          size_sets: { clothing: ["S", "M", "L", "XL"] },
          colours: [{ name: "أسود", hex: "#111111" }, { name: "أبيض", hex: "#f5f5f5" }],
        },
      });
    }
    // المنتج بيتحفظ على مسار الإدخال المجمّع، والجسم بيتحوّل لصيغة الـwire قبل ما يتبعت.
    if (path === "/products/intake" && req.method() === "POST") {
      state.lastBody = req.postDataJSON() ?? {};
      state.headers = req.headers();
      state.posts.push(state.lastBody);
      return route.fulfill({ status: 201, json: { ...PRODUCTS, variants: [] } });
    }
    // رفع الصور: الخام كجسم الطلب، فبنسجّل المسار والمحتوى عشان نتأكد إنه اتنادى بعد الحفظ.
    if (/^\/products\/[^/]+\/images\/upload$/.test(path) && req.method() === "POST") {
      state.uploads.push({ path, bytes: (req.postData() ?? "").length, type: req.headers()["content-type"] });
      return route.fulfill({ status: 201, json: { id: "img-1", url: "https://cdn.example/x.jpg", position: 0 } });
    }
    if (path === "/warehouses" && req.method() === "GET") {
      return route.fulfill({ json: [{ id: "w-1", name: "المخزن الرئيسي", is_active: true }] });
    }

    return route.fulfill({ json: [] });
  });

  return state;
}

test("a phone takes a product in three thumb-sized steps and saves it", async ({ page }) => {
  await page.setViewportSize(PHONE);
  const state = await mockShop(page);

  await page.goto("/products/intake");
  await page.waitForLoadState("networkidle");

  // الخطوة الأولى: الاسم والسعر، والزرار اللي تحت اسمه «التالي» مش «حفظ».
  await expect(page.getByTestId("product-intake")).toBeVisible();
  await expect(page.getByTestId("product-intake-save")).toHaveCount(0);
  await page.getByTestId("product-intake-name").fill("قميص كتان");
  await page.getByTestId("product-intake-price").fill("450");
  await page.getByTestId("product-intake-next").click();

  // الخطوة التانية: سطر مقاسات واحد بيتحوّل لصفوف بكمياتها.
  await expect(page.getByTestId("product-intake-step-2")).toBeVisible();
  await page.getByTestId("product-intake-sizes").fill("S 2 M 3 L 4");
  const rows = page.getByTestId("product-intake-rows").getByRole("listitem");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("S");
  // الكمية في خانة إدخال، فالقراءة من قيمتها مش من نص الصف.
  await expect(rows.first().locator("input")).toHaveValue("2");

  // زرار الزيادة بيزوّد قطعة على المقاس ده.
  await page.getByRole("button", { name: "M +" }).click();
  await expect(rows.nth(1).locator("input")).toHaveValue("4");

  await page.getByTestId("product-intake-next").click();

  // الخطوة التالتة: مراجعة بالأرقام قبل أي حفظ.
  await expect(page.getByTestId("product-intake-step-3")).toBeVisible();
  await expect(page.getByTestId("product-intake-step-3")).toContainText("قميص كتان");
  // 2 + 4 + 4 = 10 قطعة
  await expect(page.getByTestId("product-intake-step-3")).toContainText("10");

  await page.getByTestId("product-intake-save").click();

  // الحفظ على نفس مسار المنتج في الديسكتوب: تركيبة لكل مقاس، ومفتاح واحد.
  await expect.poll(() => state.posts.length).toBe(1);
  const body = state.lastBody;
  expect(body.title).toBe("قميص كتان");
  expect(body.variants).toHaveLength(3);
  // القطع بتوصل للـwire بالكمية اللي اتكتبت في السطر (+ الزيادة)
  expect(body.variants.map((v) => v.stock)).toEqual([2, 4, 4]);
  // السعر على الـwire نص بمنزلتين (450 جنيه = "450.00")، زي ما الديسكتوب بيبعت
  expect(body.variants.every((v) => v.price === "450.00")).toBe(true);
  // المقاس بيتحفظ كـoption_values، زي ما الديسكتوب بيبعت
  expect(body.variants.map((v) => v.option_values.size ?? v.option_values.Size)).toEqual(["S", "M", "L"]);
  // المنتج بيتحفظ قابل للبيع فورًا، والكمية الافتتاحية على المخزن الافتراضي
  expect(body.status).toBe("active");
  expect(body.warehouse_id).toBe("w-1");
  // مفتاح الإرسال موجود في الهيدر عشان إعادة المحاولة ما تعملش منتج تاني
  expect(state.headers["idempotency-key"]).toBeTruthy();
});

test("the add button opens the phone intake on a phone and the full form on a desktop", async ({
  page,
}) => {
  await mockShop(page);

  await page.setViewportSize(PHONE);
  await page.goto("/cashier/products");
  await page.waitForLoadState("networkidle");
  const phoneAdd = page.getByTestId("catalog-add-product").or(page.getByTestId("catalog-add-product-empty")).first();
  await expect(phoneAdd).toHaveAttribute("href", "/products/intake");

  await page.setViewportSize(DESKTOP);
  await page.goto("/cashier/products");
  await page.waitForLoadState("networkidle");
  const desktopAdd = page.getByTestId("catalog-add-product").or(page.getByTestId("catalog-add-product-empty")).first();
  await expect(desktopAdd).toHaveAttribute("href", "/cashier/products/new");
});

test("the intake refuses to move on with nothing typed", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await mockShop(page);

  await page.goto("/products/intake");
  await page.waitForLoadState("networkidle");

  await page.getByTestId("product-intake-next").click();
  await expect(page.getByTestId("product-intake-error")).toBeVisible();
  await expect(page.getByTestId("product-intake-step-1")).toBeVisible();
});

test("a photo shot on the phone is uploaded after the product is saved", async ({ page }) => {
  await page.setViewportSize(PHONE);
  const state = await mockShop(page);
  await page.goto("/products/intake");
  await page.waitForLoadState("networkidle");

  await page.getByTestId("product-intake-name").fill("قميص كتان");
  await page.getByTestId("product-intake-price").fill("450");

  // الكاميرا الخلفية على الموبايل: نفس الـinput اللي بيتفتح بـcapture=environment.
  const camera = page.getByTestId("product-intake-camera-input");
  await expect(camera).toHaveAttribute("capture", "environment");
  await expect(camera).toHaveAttribute("accept", "image/*");
  await camera.setInputFiles({ name: "shot.jpg", mimeType: "image/jpeg", buffer: Buffer.from("fake-jpeg-bytes") });

  const photoList = page.getByTestId("product-intake-photo-list");
  await expect(photoList.locator("li")).toHaveCount(1);
  await expect(photoList.locator("img")).toHaveCount(1);
  // أول صورة هي الغلاف، فبتتحمل شارة الغلاف.
  await expect(page.getByTestId("product-intake-photos")).toContainText("الغلاف");

  await page.getByTestId("product-intake-next").click();
  await page.getByTestId("product-intake-sizes").fill("S 2 M 3");
  await page.getByTestId("product-intake-next").click();
  await expect(page.getByTestId("product-intake-step-3")).toContainText("1 صور المنتج");

  await page.getByTestId("product-intake-save").click();

  await expect.poll(() => state.posts.length).toBe(1);
  await expect.poll(() => state.uploads.length).toBe(1);
  // الصورة اترفعت للمنتج اللي اتحفظ فعلاً، وخام كـimage/jpeg.
  expect(state.uploads[0].path).toBe(`/products/${PRODUCTS.id}/images/upload`);
  expect(state.uploads[0].type).toContain("image/jpeg");
  expect(state.uploads[0].bytes).toBeGreaterThan(0);
});

test("a photo can be removed before saving and never reaches the upload", async ({ page }) => {
  await page.setViewportSize(PHONE);
  const state = await mockShop(page);
  await page.goto("/products/intake");
  await page.waitForLoadState("networkidle");

  await page.getByTestId("product-intake-gallery-input").setInputFiles([
    { name: "a.jpg", mimeType: "image/jpeg", buffer: Buffer.from("aaa") },
    { name: "b.jpg", mimeType: "image/jpeg", buffer: Buffer.from("bbb") },
  ]);
  const photoList = page.getByTestId("product-intake-photo-list");
  await expect(photoList.locator("li")).toHaveCount(2);

  await photoList.getByRole("button", { name: "حذف الصورة" }).first().click();
  await expect(photoList.locator("li")).toHaveCount(1);
  await expect(photoList.locator("img")).toHaveCount(1);
  // الصورة التانية بقت الغلاف بعد حذف الأولى.
  await expect(page.getByTestId("product-intake-photos")).toContainText("الغلاف");

  await page.getByTestId("product-intake-name").fill("بنطلون");
  await page.getByTestId("product-intake-price").fill("600");
  await page.getByTestId("product-intake-next").click();
  await page.getByTestId("product-intake-sizes").fill("M 1");
  await page.getByTestId("product-intake-next").click();
  await page.getByTestId("product-intake-save").click();

  await expect.poll(() => state.uploads.length).toBe(1);
});
