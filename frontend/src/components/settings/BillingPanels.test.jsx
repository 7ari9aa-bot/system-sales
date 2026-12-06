import { describe, expect, test } from "vitest";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import { invoiceRow, usageFeatureLabel } from "./BillingPanels";

const SECTION_19_PAGES = ["current-plan", "usage", "invoices", "billing-details"];

describe("section 19 copy", () => {
  test("every live page has a title and a description in both languages", () => {
    for (const page of SECTION_19_PAGES) {
      for (const [lang, dict] of [
        ["ar", ar],
        ["en", en],
      ]) {
        for (const field of ["title", "desc"]) {
          const key = `settings.billing.pages.${page}.${field}`;
          expect(dict[key], `${lang} is missing ${key}`).toBeTruthy();
        }
      }
    }
  });

  test("the panels' labels exist in both languages", () => {
    const keys = [
      "settings.billing.plan.title",
      "settings.billing.plan.desc",
      "settings.billing.plan.none",
      "settings.billing.plan.name",
      "settings.billing.plan.price",
      "settings.billing.plan.status",
      "settings.billing.plan.trialEnds",
      "settings.billing.plan.renews",
      "settings.billing.plan.renewal",
      "settings.billing.plan.autoRenews",
      "settings.billing.plan.endsAtPeriodEnd",
      "settings.billing.plan.trialNoCharge",
      "settings.billing.plan.whereToEdit",
      "settings.billing.usage.title",
      "settings.billing.usage.desc",
      "settings.billing.usage.empty",
      "settings.billing.usage.whereToEdit",
      "settings.billing.usage.aiConsumption",
      "settings.billing.usage.features.max_users",
      "settings.billing.usage.features.ai_agents",
      "settings.billing.usage.features.channels",
      "settings.billing.invoices.title",
      "settings.billing.invoices.desc",
      "settings.billing.invoices.empty",
      "settings.billing.invoices.whereToEdit",
      "settings.billing.billingDetails.title",
      "settings.billing.billingDetails.desc",
      "settings.billing.billingDetails.body",
    ];
    for (const key of keys) {
      expect(ar[key], `ar is missing ${key}`).toBeTruthy();
      expect(en[key], `en is missing ${key}`).toBeTruthy();
    }
  });

  test("every subscription status the API can return has a label", () => {
    // `GET /billing/subscription` returns one of these, and a page that renders the raw
    // enum in an otherwise Arabic screen is the failure this catches.
    for (const status of ["active", "trialing", "past_due", "canceled", "expired"]) {
      for (const [lang, dict] of [
        ["ar", ar],
        ["en", en],
      ]) {
        const key = `settings.billing.plan.statuses.${status}`;
        expect(dict[key], `${lang} is missing ${key}`).toBeTruthy();
      }
    }
  });

  test("every metered feature the usage endpoint can return has a label", () => {
    // `GET /billing/usage/summary` returns entitlement feature codes, and the page
    // printed them raw ("ai_agents 0/1", "max_users 1/3").
    for (const feature of ["max_users", "ai_agents", "channels"]) {
      for (const [lang, dict] of [
        ["ar", ar],
        ["en", en],
      ]) {
        const key = `settings.billing.usage.features.${feature}`;
        expect(dict[key], `${lang} is missing ${key}`).toBeTruthy();
        expect(dict[key]).not.toBe(feature);
      }
    }
  });
});

describe("usageFeatureLabel", () => {
  // Strict to one dictionary, so a missing Arabic label cannot hide behind English.
  const tFor = (dict) => (key, fallback) => dict[key] ?? fallback;

  test("the reported raw keys now read as Arabic", () => {
    expect(usageFeatureLabel("ai_agents", tFor(ar))).toBe("وكلاء الذكاء الاصطناعي");
    expect(usageFeatureLabel("max_users", tFor(ar))).toBe("المستخدمون");
  });

  test("an unknown feature falls back to its code, never blank", () => {
    expect(usageFeatureLabel("teleport", tFor(ar))).toBe("teleport");
  });
});

describe("invoiceRow", () => {
  test("prints the money with its currency and skips what the row does not have", () => {
    const pairs = invoiceRow({
      id: "i1",
      number: "INV-1",
      status: "paid",
      total: "1200.00",
      currency: "EGP",
      issued_at: "2026-11-01T10:00:00Z",
      period_start: null,
      period_end: null,
    });
    const asObject = Object.fromEntries(pairs);
    expect(asObject.number).toBe("INV-1");
    // A code reads as a word, money is grouped with a space before its
    // currency, and dates read as days — never raw codes, raw ISO or a number
    // stuck to its currency.
    expect(asObject.status).toBe("Paid");
    expect(asObject.total).toBe("1,200.00 EGP");
    expect(asObject.issued).toBe("1 Nov 2026");
    expect(asObject.period).toBeUndefined();
  });

  test("a snapshot invoice shows its period", () => {
    const pairs = Object.fromEntries(
      invoiceRow({ number: "INV-2", period_start: "2026-10-01", period_end: "2026-10-31" }),
    );
    expect(pairs.period).toBe("1 Oct 2026 → 31 Oct 2026");
  });

  test("an unusable row is empty, never a throw", () => {
    expect(invoiceRow(null)).toEqual([]);
    expect(invoiceRow("nope")).toEqual([]);
  });
});
