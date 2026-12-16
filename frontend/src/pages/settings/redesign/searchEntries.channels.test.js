/**
 * Failing-first: the channels search entries (W1's search consumes this at
 * integration). Exact shape: {id, label, helper, synonyms: [...], route,
 * controlId}. Every control on the channels pages is covered, with
 * Arabic/English/dialect synonyms from the second research §4.5 — and
 * nothing points at a control that does not exist (no API-key entry: the
 * page was omitted because no key-issuance backend exists).
 */
import { describe, expect, test } from "vitest";
import { channelsSearchEntries } from "./searchEntries.channels";

const REQUIRED = [
  // [route, controlId fragment]
  ["/settings/channels", "rd-channel-whatsapp"],
  ["/settings/channels", "rd-channel-messenger"],
  ["/settings/channels", "rd-channel-instagram"],
  ["/settings/channels", "rd-channel-telegram"],
  ["/settings/channels", "rd-greeting-text"],
  ["/settings/notifications", "rd-notif-order_received"],
  ["/settings/notifications", "rd-notif-low_stock"],
  ["/settings/notifications", "rd-low-stock-threshold"],
  ["/settings/notifications", "rd-notif-digest"],
  ["/settings/notifications", "rd-quiet-start"],
  ["/settings/notifications", "rd-sound-picker"],
  ["/settings/account", "rd-account-name"],
  ["/settings/account", "rd-account-phone"],
  ["/settings/account", "rd-account-language"],
  ["/settings/security/password", "rd-password-new"],
  ["/settings/security/two-factor", "rd-mfa-status"],
  ["/settings/security/screen-lock", "rd-screen-lock"],
  ["/settings/security/devices", "rd-devices"],
  ["/settings/security/email", "rd-email-change"],
  ["/settings/account/closure", "rd-account-closure"],
  ["/settings/advanced/einvoice", "rd-einvoice-connect"],
  ["/settings/advanced/einvoice", "rd-einvoice-vat"],
  ["/settings/advanced/einvoice", "rd-einvoice-warn_hours"],
  ["/settings/advanced/barcode", "rd-barcode-auto_generate"],
  ["/settings/advanced/billing", "rd-billing-plan"],
  ["/settings/advanced/billing", "rd-billing-invoices"],
  ["/settings/advanced/billing", "rd-billing-plan-change"],
  ["/settings/shop/history", "shop-history"],
];

describe("channelsSearchEntries", () => {
  test("every entry has the exact shape W1's search consumes", () => {
    expect(Array.isArray(channelsSearchEntries)).toBe(true);
    expect(channelsSearchEntries.length).toBeGreaterThan(10);
    const ids = new Set();
    for (const entry of channelsSearchEntries) {
      expect(typeof entry.id).toBe("string");
      expect(entry.id.length).toBeGreaterThan(0);
      expect(ids.has(entry.id)).toBe(false);
      ids.add(entry.id);
      expect(typeof entry.label).toBe("string");
      expect(typeof entry.helper).toBe("string");
      expect(Array.isArray(entry.synonyms)).toBe(true);
      expect(entry.synonyms.length).toBeGreaterThan(0);
      expect(typeof entry.route).toBe("string");
      expect(entry.route.startsWith("/settings/")).toBe(true);
      expect(typeof entry.controlId).toBe("string");
    }
  });

  test("every control on the channels pages is covered", () => {
    const covered = new Set(
      channelsSearchEntries.map((e) => `${e.route}::${e.controlId}`)
    );
    for (const [route, controlId] of REQUIRED) {
      expect(covered.has(`${route}::${controlId}`)).toBe(true);
    }
  });

  test("synonyms cover Arabic, English and dialect for the big words", () => {
    const all = channelsSearchEntries.flatMap((e) => e.synonyms.map((s) => s.toLowerCase()));
    for (const word of [
      "واتساب", "whatsapp",
      "ماسنجر", "messenger",
      "إنستغرام", "إنستجرام", "instagram",
      "تنبيه", "إشعار", "notification",
      "باركود", "barcode",
      "فاتورة إلكترونية", "zatca",
      "كلمة السر", "password",
      // Cashier PINs ("رقم سري"/"pin") are W2's shop scope, not these pages —
      // they are covered by searchEntries.shop.js, not here.
    ]) {
      expect(all).toContain(word.toLowerCase());
    }
  });

  test("quick replies are findable and honest (no stored-replies backend yet)", () => {
    const entry = channelsSearchEntries.find((e) => e.synonyms.includes("ردود سريعة"));
    expect(entry).toBeTruthy();
    expect(entry.route).toBe("/settings/channels");
    expect(entry.controlId).toBe("rd-quick-replies-note");
    expect(entry.helper).toContain("لسه");
  });

  test("nothing points at a control that does not exist (no fake API-key page)", () => {
    const text = JSON.stringify(channelsSearchEntries).toLowerCase();
    expect(text).not.toContain("api key");
    expect(text).not.toContain("مفتاح الربط");
    for (const entry of channelsSearchEntries) {
      expect(entry.route).not.toBe("/settings/advanced/api");
    }
  });
});
