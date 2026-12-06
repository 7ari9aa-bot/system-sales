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
import SettingsLayout, { accountMenuLabel } from "./SettingsLayout";

vi.mock("@/lib/api", () => ({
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

const tFor = (dict) => (key, fallback) => dict[key] ?? fallback ?? key;

describe("accountMenuLabel", () => {
  test("an owner on starter reads role · Starter, in both languages", () => {
    expect(
      accountMenuLabel({ roleCode: "owner", planName: "Starter", t: tFor(ar) })
    ).toBe("مالك · Starter");
    expect(
      accountMenuLabel({ roleCode: "owner", planName: "Starter", t: tFor(en) })
    ).toBe("Owner · Starter");
  });

  test("no subscription means the role alone — never a made-up plan", () => {
    expect(accountMenuLabel({ roleCode: "owner", planName: null, t: tFor(ar) })).toBe(
      "مالك"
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
