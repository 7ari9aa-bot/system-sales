/**
 * shopStaffSearchEntries, failing-first: the search index W1 consumes.
 *
 * Every entry is {id, label, helper, synonyms, route, controlId}. Every
 * control on the five shop screens must be findable in plain words (Arabic,
 * English, dialect, common misspellings — research §4.5), and sizes/colours
 * must point at the product screen with "المقاسات تُضاف مع المنتج".
 */
import { describe, expect, it } from "vitest";

import { shopStaffSearchEntries } from "./searchEntries.shopStaff";

const SHOP_ROUTES = [
  "/settings/shop",
  "/settings/shop/hours",
  "/settings/shop/branches",
  "/settings/shop/branches/:branchId",
  "/settings/shop/inventory",
  "/settings/shop/purchasing",
  "/settings/shop/catalog",
  "/settings/shop/policies",
  "/settings/staff",
  "/settings/staff/pin",
  "/settings/staff/permissions",
  "/settings/staff/shift-cash",
  "/settings/staff/policy",
  "/settings/receipt",
  "/settings/receipt/tax",
  "/settings/receipt/payments",
  "/settings/returns",
  "/settings/returns/discounts",
  "/settings/returns/pricing",
  "/settings/returns/deposit",
  "/cashier/products/new",
  // Low-stock alert lives on W3's notifications page; the entry below points
  // there so the plain words still find it.
  "/settings/notifications",
];

describe("shopStaffSearchEntries", () => {
  it("every entry has the exact shape W1 consumes", () => {
    expect(shopStaffSearchEntries.length).toBeGreaterThan(20);
    for (const e of shopStaffSearchEntries) {
      expect(typeof e.id).toBe("string");
      expect(e.id.length).toBeGreaterThan(0);
      expect(typeof e.label).toBe("string");
      expect(typeof e.helper).toBe("string");
      expect(Array.isArray(e.synonyms)).toBe(true);
      expect(e.synonyms.length).toBeGreaterThan(0);
      expect(typeof e.route).toBe("string");
      expect(typeof e.controlId).toBe("string");
    }
    const ids = shopStaffSearchEntries.map((e) => e.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("every route is a shop function page or the product screen", () => {
    for (const e of shopStaffSearchEntries) {
      const route = e.route.replace(/\/branches\/[^/]+$/, "/branches/:branchId");
      expect(SHOP_ROUTES).toContain(e.route === route ? e.route : route);
    }
  });

  function findBySynonym(word) {
    return shopStaffSearchEntries.filter((e) => e.synonyms.includes(word));
  }

  it("tax words land on the receipt screen's tax rate", () => {
    for (const word of ["ضريبة", "الضريبه", "قيمة مضافة", "VAT", "tax"]) {
      const hits = findBySynonym(word);
      expect(hits.length).toBeGreaterThan(0);
      expect(hits.some((e) => e.route === "/settings/receipt/tax" && e.controlId === "receipt-tax-rate")).toBe(true);
    }
  });

  it("receipt words land on what appears on the receipt", () => {
    for (const word of ["فاتورة", "فاتوره", "إيصال", "وصل", "receipt", "bill"]) {
      const hits = findBySynonym(word);
      expect(hits.some((e) => e.route === "/settings/receipt")).toBe(true);
    }
  });

  it("discount, return and cashier words land on their screens", () => {
    expect(findBySynonym("خصم").some((e) => e.route === "/settings/returns/discounts")).toBe(true);
    expect(findBySynonym("discount").some((e) => e.route === "/settings/returns/discounts")).toBe(true);
    expect(findBySynonym("مرتجع").some((e) => e.route === "/settings/returns")).toBe(true);
    expect(findBySynonym("return").some((e) => e.route === "/settings/returns")).toBe(true);
    expect(findBySynonym("refund").some((e) => e.route === "/settings/returns")).toBe(true);
    expect(findBySynonym("كاشير").some((e) => e.route === "/settings/staff")).toBe(true);
    expect(findBySynonym("PIN").some((e) => e.route === "/settings/staff/pin")).toBe(true);
    expect(findBySynonym("موظف").some((e) => e.route === "/settings/staff")).toBe(true);
    expect(findBySynonym("فرع").some((e) => e.route === "/settings/shop/branches")).toBe(true);
    expect(findBySynonym("branch").some((e) => e.route === "/settings/shop/branches")).toBe(true);
  });

  it("sizes and colours live in the shell index only — this fragment must not duplicate them", () => {
    // The shell index (settingsSearchEntries) owns the sizes deep-link to
    // /cashier/products/new; the fragment dropped its duplicate at integration
    // so search never shows the same result twice.
    expect(
      shopStaffSearchEntries.some((e) => e.route === "/cashier/products/new"),
    ).toBe(false);
    expect(shopStaffSearchEntries.some((e) => e.id === "size-color")).toBe(false);
  });

  it("loyalty has no entry — there is no loyalty screen to land on", () => {
    expect(findBySynonym("loyalty").length).toBe(0);
    expect(shopStaffSearchEntries.some((e) => e.id === "loyalty-points")).toBe(false);
  });

  it("the plain-Arabic labels from the research are the entry labels", () => {
    const labels = shopStaffSearchEntries.map((e) => e.label);
    for (const label of [
      "الضريبة في الفاتورة",
      "ماذا يظهر في الفاتورة؟",
      "المرتجع خلال كم يوم؟",
      "ماذا يستطيع أمين الصندوق أن يفعل؟",
      "الرقم السري للمالك",
      "نبّهني قبل نفاد المقاس",
      "العملة: جنيه مصري / ريال سعودي",
    ]) {
      expect(labels).toContain(label);
    }
  });
});
