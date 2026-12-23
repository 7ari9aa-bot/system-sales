import { describe, expect, test } from "vitest";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import {
  buildPlanChangeLead,
  currentPlanPriceLabel,
  featureLabel,
  invoiceRow,
  renewalValue,
  usageFeatureLabel,
  usageTone,
} from "./BillingPanels";

const tFor = (dict) => (key, fallback) => dict[key] ?? fallback ?? key;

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

describe("renewalValue", () => {
  test("a trial with auto-renew ON converts — it must not say 'no auto-charge' next to an ON toggle", () => {
    expect(renewalValue({ status: "trialing", autoRenew: true, t: tFor(ar) })).toBe(
      "يتجدد تلقائياً"
    );
    expect(renewalValue({ status: "trialing", autoRenew: true, t: tFor(en) })).toBe(
      "Auto-renews"
    );
  });

  test("a trial with auto-renew OFF ends with no charge, as the toggle says", () => {
    expect(renewalValue({ status: "trialing", autoRenew: false, t: tFor(en) })).toBe(
      "Trial ends — no automatic charge"
    );
  });

  test("a live plan follows the toggle, and a cancelled one ends at period end", () => {
    const t = tFor(en);
    expect(renewalValue({ status: "active", autoRenew: true, t })).toBe("Auto-renews");
    expect(renewalValue({ status: "active", autoRenew: false, t })).toBe("—");
    // D17 (round 2): the dead cancel flag is gone; status "canceled" is
    // what says a plan ends at period end now.
    expect(renewalValue({ status: "canceled", autoRenew: true, t })).toBe(
      "Ends at period end"
    );
  });
});

describe("featureLabel", () => {
  test("raw meter keys render as proper labels instead of code (UX N8)", () => {
    expect(featureLabel("ai_agents", true)).toBe("وكلاء الذكاء الاصطناعي");
    expect(featureLabel("ai_agents", false)).toBe("AI agents");
    expect(featureLabel("max_users", true)).toBe("المستخدمون (المقاعد)");
    expect(featureLabel("max_users", false)).toBe("Users (seats)");
    expect(featureLabel("ai_tokens", false)).toBe("AI tokens");
  });

  test("an unknown feature still shows its key rather than a blank", () => {
    expect(featureLabel("future_feature", false)).toBe("future_feature");
  });
});

describe("usageTone", () => {
  test("80% is near the limit, 100% is at it, below is quiet, unlimited never warns", () => {
    expect(usageTone({ used: 79, limit: 100 })).toBeNull();
    expect(usageTone({ used: 80, limit: 100 })).toBe("near");
    expect(usageTone({ used: 99, limit: 100 })).toBe("near");
    expect(usageTone({ used: 100, limit: 100 })).toBe("at");
    expect(usageTone({ used: 120, limit: 100 })).toBe("at");
    expect(usageTone({ used: 999, limit: null, isUnlimited: true })).toBeNull();
    expect(usageTone({ used: 5, limit: 0 })).toBeNull();
  });
});

describe("buildPlanChangeLead", () => {
  test("a plan-change request is a contact-sales lead on the billing topic, with the plans in the message", () => {
    const lead = buildPlanChangeLead({
      requestType: "change_plan",
      requestedPlan: "Pro",
      currentPlan: "Starter",
      message: "We outgrew starter.",
      email: "owner@example.com",
      name: "Luna Owner",
      locale: "ar",
    });
    expect(lead.kind).toBe("contact_sales");
    expect(lead.topic).toBe("billing");
    expect(lead.email).toBe("owner@example.com");
    expect(lead.message).toContain("Starter");
    expect(lead.message).toContain("Pro");
    expect(lead.message).toContain("We outgrew starter.");
  });

  test("a cancel request carries no requested plan, and no payment path is promised", () => {
    const lead = buildPlanChangeLead({
      requestType: "cancel",
      requestedPlan: "",
      currentPlan: "Pro",
      message: "",
      email: "owner@example.com",
      name: null,
      locale: "en",
    });
    expect(lead.kind).toBe("contact_sales");
    expect(lead.topic).toBe("billing");
    expect(lead.message).toContain("Pro");
    expect(lead.message).not.toContain("Requested plan:");
    expect(lead.message).not.toMatch(/checkout|pay now/i);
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

describe("currentPlanPriceLabel (legacy USD guard)", () => {
  const t = tFor(en);
  test("never renders the legacy USD plan row as a price", () => {
    for (const price of ["10", "25", "49"]) {
      expect(
        currentPlanPriceLabel({ price, currency: "USD", interval: "month" }, t, "en"),
      ).toBe("—");
    }
    expect(currentPlanPriceLabel({ price: "10", currency: "usd" }, t, "ar")).toBe("—");
  });
  test("renders a real per-country price and the free plan", () => {
    expect(
      currentPlanPriceLabel({ price: "590", currency: "EGP", interval: "month" }, t, "en"),
    ).toContain("590");
    expect(currentPlanPriceLabel({ price: "0", currency: "USD" }, t, "en")).toBe(en["rd.billing.free"]);
    expect(currentPlanPriceLabel(null, t, "en")).toBe("—");
    expect(currentPlanPriceLabel({ price: "x", currency: "EGP" }, t, "en")).toBe("—");
  });
});
