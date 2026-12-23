/**
 * Failing-first: Advanced — billing (الخطة والفوترة).
 *
 * Current plan + renewal + payment method as READ-ONLY context blocks at the
 * top (allowed: they answer the decision on this page), invoices list below,
 * plan-change sales-lead form (honest: there is NO plan-change/cancel/payment
 * endpoint — the form creates a sales lead, it does not change the
 * subscription). The 4 fully read-only billing pages are DROPPED
 * (billing/usage, billing/invoices, billing/billing-details, /settings/usage).
 * Owner-only.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AdvancedBillingSettings, { planContextRows } from "./AdvancedBillingSettings";

const SUBSCRIPTION = {
  status: "trialing",
  current_period_end: "2027-01-06T00:00:00Z",
  auto_renew: false,
  plan: { name: "Starter", price: "0", currency: "EGP", interval: "month" },
};

let roleCode = "owner";
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn((path) => {
    if (path === "/billing/subscription") {
      return Promise.resolve({
        status: "trialing",
        current_period_end: "2027-01-06T00:00:00Z",
        auto_renew: false,
        plan: { name: "Starter", price: "0", currency: "EGP", interval: "month" },
      });
    }
    if (path === "/billing/invoices") return Promise.resolve({ items: [] });
    return Promise.resolve(null);
  }),
  publicApi: vi.fn(() => Promise.resolve({})),
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ access: { roleCode }, canWrite: true }),
}));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { email: "owner@example.com", full_name: "Hamed Adel" },
  }),
}));

beforeEach(() => {
  roleCode = "owner";
});

const render = (page) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <AdvancedBillingSettings page={page} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("AdvancedBillingSettings (redesign)", () => {
  test("renders the current plan + renewal as read-only context", () => {
    // The subscription loads in useEffect, so the static render shows the
    // loading state; the rows themselves are tested through the pure helper.
    const html = render();
    expect(html).toContain('data-testid="rd-billing-plan"');
  });

  test("planContextRows renders the plan name, trial end and renewal rule", () => {
    const t = (key, fallback) => fallback ?? key;
    const rows = planContextRows(SUBSCRIPTION, t, "ar");
    // Arabic plan name + free, never «Starter» / «0.00 EGP» on an Arabic page.
    expect(rows.map((row) => row.value).join(" ")).toContain("البداية");
    expect(rows.map((row) => row.value).join(" ")).not.toContain("Starter");
    expect(rows[1].value).toBe("rd.billing.free");
    // Trial, no auto-renew: the renewal row says the trial ends with no charge.
    const renewal = rows[rows.length - 1];
    expect(renewal.label).toBe("settings.billing.plan.renewal");
    expect(renewal.value).toBe("settings.billing.plan.trialNoCharge");
    // Trial-end row carries the period-end date.
    expect(rows[3].value).toMatch(/2027/);
  });

  test("planContextRows never shows the legacy USD price", () => {
    const t = (key, fallback) => fallback ?? key;
    const rows = planContextRows(
      { ...SUBSCRIPTION, plan: { name: "Basic", price: "10", currency: "USD", interval: "month" } },
      t,
      "ar",
    );
    expect(rows[1].value).toBe("—");
    expect(rows.map((row) => row.value).join(" ")).not.toContain("USD");
  });

  test("says plainly there is no stored payment method / checkout path", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-billing-payment"');
    expect(html).toMatch(/لا توجد طريقة دفع محفوظة|no saved payment method/i);
  });

  test("each function has its own page: invoices and renewal are not stacked here", () => {
    const html = render();
    expect(html).not.toContain('data-testid="rd-billing-invoices"');
    expect(html).not.toContain('data-testid="rd-billing-policies"');
    expect(html).not.toContain('data-testid="rd-fiscal-month"'); // dead key, removed
    expect(html).toContain('href="/settings/plan"');
    expect(render("invoices")).toContain('data-testid="rd-billing-invoices"');
    const renewal = render("renewal");
    expect(renewal).toContain("سياسات التجديد");
    expect(renewal).not.toContain('data-testid="rd-billing-invoices"');
  });

  test("plan change lives once, on the merged plan page compare tab", () => {
    const html = render();
    expect(html).toContain('href="/settings/plan?tab=compare"');
    expect(html).not.toContain('data-testid="rd-billing-plan-change"');
  });

  test("the plan-change form is not duplicated on the billing page for anyone", () => {
    roleCode = "cashier";
    const html = render();
    expect(html).not.toContain('data-testid="rd-billing-plan-change"');
  });

  test("no invoice download button (no download endpoint exists)", () => {
    const html = render();
    expect(html).not.toContain('data-testid="rd-billing-invoice-download"');
  });
});
