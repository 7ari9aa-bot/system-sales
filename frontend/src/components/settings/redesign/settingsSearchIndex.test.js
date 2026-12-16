/**
 * Settings search index — failing-first.
 *
 * The shell's search must understand plain words (research §4.5): Arabic + English +
 * dialect + common misspellings, hamza/alef-insensitive, and every result must carry the
 * EXACT entry shape siblings must match: {id, label, helper, synonyms, route, controlId}.
 * Results jump straight to the control (route + controlId), never to a category page.
 * "No results" is never a dead end: the 3 closest settings + a support link.
 */
import { describe, expect, test } from "vitest";
import {
  normalizeArabic,
  searchSettingsEntries,
  closestSettingsEntries,
  settingsSearchEntries,
  SETTINGS_SEARCH_SUPPORT,
} from "./settingsSearchIndex";

describe("normalizeArabic", () => {
  test("hamza/alef variants collapse: الضريبه (no hamza) matches الضريبة", () => {
    expect(normalizeArabic("الضريبه")).toBe(normalizeArabic("الضريبة"));
    expect(normalizeArabic("فاتوره")).toBe(normalizeArabic("فاتورة"));
    expect(normalizeArabic("إيصال")).toBe(normalizeArabic("ايصال"));
  });

  test("alef forms and teh marbuta collapse", () => {
    expect(normalizeArabic("أحمد")).toBe(normalizeArabic("احمد"));
    expect(normalizeArabic("إرجاع")).toBe(normalizeArabic("ارجاع"));
    expect(normalizeArabic("آية")).toBe(normalizeArabic("اية"));
  });

  test("diacritics and tatweel are stripped, case is lowered", () => {
    expect(normalizeArabic("الضَّريبة")).toBe(normalizeArabic("الضريبة"));
    expect(normalizeArabic("TAX")).toBe("tax");
    expect(normalizeArabic("  الخصم   الكبير  ")).toBe("الخصم الكبير");
  });
});

describe("settingsSearchEntries shape", () => {
  test("every entry carries the exact sibling contract shape", () => {
    expect(settingsSearchEntries.length).toBeGreaterThanOrEqual(12);
    const ids = new Set();
    for (const entry of settingsSearchEntries) {
      expect(typeof entry.id).toBe("string");
      expect(entry.id.length).toBeGreaterThan(0);
      expect(ids.has(entry.id)).toBe(false);
      ids.add(entry.id);
      expect(typeof entry.label).toBe("string");
      expect(typeof entry.helper).toBe("string");
      expect(entry.helper.length).toBeGreaterThan(0);
      expect(Array.isArray(entry.synonyms)).toBe(true);
      expect(entry.synonyms.length).toBeGreaterThan(0);
      expect(typeof entry.route).toBe("string");
      expect(entry.route.startsWith("/")).toBe(true);
      expect("controlId" in entry).toBe(true);
    }
  });

  test("the shell covers the 6 items + account + the 4 Advanced items", () => {
    const routes = settingsSearchEntries.map((entry) => entry.route);
    for (const route of [
      "/settings/shop",
      "/settings/staff",
      "/settings/receipt",
      "/settings/returns",
      "/settings/channels",
      "/settings/notifications",
      "/settings/account",
      "/settings/advanced/einvoice",
      "/settings/advanced/barcode",
      "/settings/advanced/billing",
    ]) {
      expect(routes).toContain(route);
    }
  });
});

describe("searchSettingsEntries", () => {
  test("finds tax by the misspelled الضريبه and by English tax / VAT", () => {
    const byMisspelling = searchSettingsEntries(settingsSearchEntries, "الضريبه");
    expect(byMisspelling[0].route).toBe("/settings/receipt/tax");
    expect(searchSettingsEntries(settingsSearchEntries, "tax")[0].route).toBe("/settings/receipt/tax");
    expect(searchSettingsEntries(settingsSearchEntries, "VAT")[0].route).toBe("/settings/receipt/tax");
  });

  test("finds the receipt by إيصال / فاتوره / receipt", () => {
    for (const query of ["فاتوره", "receipt"]) {
      expect(searchSettingsEntries(settingsSearchEntries, query)[0].route).toBe(
        "/settings/receipt",
      );
    }
    // "إيصال" / "وصل" legitimately match the e-invoicing pages too (their labels
    // carry إيصال), so the receipt page only has to be among the results there.
    for (const query of ["إيصال", "وصل"]) {
      const routes = searchSettingsEntries(settingsSearchEntries, query).map(
        (entry) => entry.route,
      );
      expect(routes).toContain("/settings/receipt");
    }
  });

  test("finds cashier PIN by كاشير / PIN / باسورد", () => {
    for (const query of ["PIN", "باسورد", "رقم سري"]) {
      expect(searchSettingsEntries(settingsSearchEntries, query)[0].route).toBe(
        "/settings/staff/pin",
      );
    }
    expect(
      searchSettingsEntries(settingsSearchEntries, "كاشير").map((e) => e.route),
    ).toContain("/settings/staff");
  });

  test("finds discounts, returns, branches, channels and notifications", () => {
    // "خصم" also matches the cashier max-discount control on /settings/staff
    // (its label carries خصم), so the returns page only has to be among the
    // results there; the other words are unambiguous and must rank first.
    expect(
      searchSettingsEntries(settingsSearchEntries, "خصم").map(
        (entry) => entry.route,
      ),
    ).toContain("/settings/returns/discounts");
    expect(searchSettingsEntries(settingsSearchEntries, "مرتجع")[0].route).toBe(
      "/settings/returns",
    );
    // Loyalty has no backend and no page, so it is not a search result.
    expect(
      searchSettingsEntries(settingsSearchEntries, "ولاء").map((e) => e.id),
    ).not.toContain("loyalty-points");
    expect(searchSettingsEntries(settingsSearchEntries, "فرع")[0].route).toBe("/settings/shop/branches");
    expect(searchSettingsEntries(settingsSearchEntries, "واتساب")[0].route).toBe(
      "/settings/channels",
    );
    expect(searchSettingsEntries(settingsSearchEntries, "تنبيه")[0].route).toBe(
      "/settings/notifications",
    );
  });

  test("sizes/colours point at the product screen, not at Settings — and say so", () => {
    const [hit] = searchSettingsEntries(settingsSearchEntries, "مقاس");
    expect(hit.route).toBe("/cashier/products/new");
    expect(hit.helper).toMatch(/صفحة المنتج/);
    expect(searchSettingsEntries(settingsSearchEntries, "size")[0].route).toBe(
      "/cashier/products/new",
    );
  });

  test("results jump straight to the control: every hit names its controlId", () => {
    const [hit] = searchSettingsEntries(settingsSearchEntries, "الضريبة");
    expect(hit.controlId).toBeTruthy();
    expect(typeof hit.controlId).toBe("string");
  });

  test("an empty query returns no results, an unknown query returns none", () => {
    expect(searchSettingsEntries(settingsSearchEntries, "")).toEqual([]);
    expect(searchSettingsEntries(settingsSearchEntries, "   ")).toEqual([]);
    expect(searchSettingsEntries(settingsSearchEntries, "zzzqqq")).toEqual([]);
  });

  test("search works on entries passed as a prop (no sibling fragments needed)", () => {
    const fragment = [
      {
        id: "frag",
        label: "صفحة تجريبية",
        helper: "يفعل شيئاً تجريبياً",
        synonyms: ["تجريبي", "demo"],
        route: "/settings/frag",
        controlId: "frag-control",
      },
    ];
    expect(searchSettingsEntries(fragment, "تجريبي")[0].id).toBe("frag");
    expect(searchSettingsEntries(fragment, "demo")[0].id).toBe("frag");
    expect(searchSettingsEntries(fragment, "الضريبة")).toEqual([]);
  });
});

describe("closestSettingsEntries (no-results fallback)", () => {
  test("an unknown query still returns exactly 3 closest settings, never empty", () => {
    const closest = closestSettingsEntries(settingsSearchEntries, "zzzqqq", 3);
    expect(closest).toHaveLength(3);
    for (const entry of closest) {
      expect(entry.route).toBeTruthy();
      expect(entry.label).toBeTruthy();
    }
  });

  test("a near-miss ranks its real target first", () => {
    expect(closestSettingsEntries(settingsSearchEntries, "ضريبه", 3)[0].route).toBe(
      "/settings/receipt/tax",
    );
  });
});

describe("SETTINGS_SEARCH_SUPPORT", () => {
  test("the no-results support link is a real, working contact — never a dead end", () => {
    expect(SETTINGS_SEARCH_SUPPORT.label.length).toBeGreaterThan(0);
    expect(SETTINGS_SEARCH_SUPPORT.href).toMatch(/^(https?:|mailto:)/);
  });
});

describe("owner phrasing: dialect, typos, wrapped questions (review team 1)", () => {
  test("a wrapped question still lands: عايز أغيّر الباسورد / ازاي اغير الضريبة", () => {
    expect(
      searchSettingsEntries(settingsSearchEntries, "عايز أغيّر الباسورد").map((e) => e.route),
    ).toContain("/settings/security/password");
    expect(searchSettingsEntries(settingsSearchEntries, "ازاي اغير الضريبة")[0].route).toBe(
      "/settings/receipt/tax",
    );
    expect(
      searchSettingsEntries(settingsSearchEntries, "how do i change the tax").map((e) => e.route),
    ).toContain("/settings/receipt/tax");
  });

  test("one-letter typos in longer words still land", () => {
    expect(searchSettingsEntries(settingsSearchEntries, "فاتورا")[0].route).toBe("/settings/receipt");
    expect(
      searchSettingsEntries(settingsSearchEntries, "واتسابب").map((e) => e.route),
    ).toContain("/settings/channels");
  });

  test("Arabic-Indic digits normalize like Latin digits", () => {
    expect(normalizeArabic("١٤٪")).toBe("14٪");
  });
});
