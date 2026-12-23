/**
 * The account-menu line under the name: role · live plan name.
 *
 * The menu used to render a hardcoded i18n string (`sidebar.role`:
 * "المالك · النمو" / "Owner · Growth") that never read the subscription —
 * a starter tenant was shown as "Growth", contradicting the billing page
 * (which reads `plans.name`) and pricing. The line is now composed from the
 * member's role (`/roles/me`, already loaded once by the access provider)
 * and the live plan name from `GET /billing/subscription`, with a role-only
 * fallback when there is no subscription.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import SettingsLayout, { accountMenuLabel, formatAccountMenuLine } from "./SettingsLayout";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() =>
    Promise.resolve({ status: "trialing", plan: { code: "starter", name: "Starter" } })
  ),
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "u1", full_name: "Luna Owner", email: "owner@example.com" },
    logout: vi.fn(),
  }),
}));

// The account menu's second line is "role · plan", and the plan half must be
// the server's own plan name — the same string the billing page renders from
// GET /billing/subscription and the pricing page renders from
// GET /public/markets/{country}. It used to be a hardcoded i18n string,
// "المالك · النمو" / "Owner · Growth", for a plan called Growth that the
// catalogue never sold (the catalogue is starter/basic/pro/business/
// enterprise), so the menu contradicted the billing page on every account.
// A local code->name map would drift the same way, so there is deliberately
// no mapping here: the caller passes the name the server returned, verbatim.
const CANONICAL_PLANS = [
  ["starter", "Starter"],
  ["basic", "Basic"],
  ["pro", "Pro"],
  ["business", "Business"],
  ["enterprise", "Enterprise"],
];

const tFor = (dict) => (key, fallback) => dict[key] ?? fallback ?? key;

describe("formatAccountMenuLine", () => {
  test("every catalogue plan renders under its own server name, never Growth", () => {
    for (const [, name] of CANONICAL_PLANS) {
      const line = formatAccountMenuLine({ roleLabel: "المالك", planName: name });
      expect(line).toContain(name);
      expect(line).not.toMatch(/النمو|Growth/);
    }
  });

  test("the same plan code renders the same name in both languages", () => {
    for (const [, name] of CANONICAL_PLANS) {
      expect(formatAccountMenuLine({ roleLabel: "المالك", planName: name })).toContain(name);
      expect(formatAccountMenuLine({ roleLabel: "Owner", planName: name })).toContain(name);
    }
  });

  test("a plan name passes through verbatim — no local mapping renames it", () => {
    expect(formatAccountMenuLine({ roleLabel: "Owner", planName: "Starter Plus" })).toBe(
      "Owner · Starter Plus",
    );
  });

  test("a missing half leaves the other half standing, never a placeholder plan", () => {
    expect(formatAccountMenuLine({ roleLabel: "المالك", planName: null })).toBe("المالك");
    expect(formatAccountMenuLine({ roleLabel: null, planName: "Starter" })).toBe("Starter");
    expect(formatAccountMenuLine({ roleLabel: null, planName: null })).toBe("");
    expect(formatAccountMenuLine({ roleLabel: "", planName: "" })).toBe("");
  });

  test("no hardcoded plan survives in the locale dictionaries", () => {
    expect(ar["sidebar.role"]).toBeUndefined();
    expect(en["sidebar.role"]).toBeUndefined();
  });
});

describe("accountMenuLabel", () => {
  test("an owner on starter reads role · Starter, in both languages", () => {
    expect(
      accountMenuLabel({ roleCode: "owner", planName: "Starter", t: tFor(ar) })
    ).toBe("مالك المحل · Starter");
    expect(
      accountMenuLabel({ roleCode: "owner", planName: "Starter", t: tFor(en) })
    ).toBe("Store owner · Starter");
  });

  test("no subscription means the role alone — never a made-up plan", () => {
    expect(accountMenuLabel({ roleCode: "owner", planName: null, t: tFor(ar) })).toBe(
      "مالك المحل"
    );
    expect(
      accountMenuLabel({ roleCode: "manager", planName: undefined, t: tFor(en) })
    ).toBe("Manager");
  });

  test("an unknown role code falls back to the code itself, and a missing role to the plan", () => {
    expect(
      accountMenuLabel({ roleCode: "superuser", planName: "Pro", t: tFor(en) })
    ).toBe("superuser · Pro");
    expect(
      accountMenuLabel({ roleCode: null, planName: "Starter", t: tFor(en) })
    ).toBe("Starter");
    expect(accountMenuLabel({ roleCode: null, planName: null, t: tFor(en) })).toBe("");
  });
});

describe("SettingsLayout account menu", () => {
  test("the rendered menu never shows the hardcoded Growth plan", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <MemoryRouter initialEntries={["/settings/billing/current-plan"]}>
          <SettingsLayout />
        </MemoryRouter>
      </I18nProvider>
    );
    expect(html).not.toContain("النمو");
    expect(html).not.toContain("Growth");
  });
});
