/**
 * The settings sidebar account pill shows the BRAND name, not the email
 * (HAMED, 2026-12-07). It used to render `full_name` else the email local
 * part — the person's name or the email, never the store.
 *
 * Failing-first: written before the fix, against the unfixed code.
 * (The existing SettingsLayout.test.jsx keeps its own AuthContext mock;
 * this file has the brand-name account.)
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import SettingsLayout from "./SettingsLayout";

// The production test account (Worker B, read-only census 2026-12-07).
const TEST_USER = {
  id: "440b0097-4031-4ee0-bbb7-11a889ebaa9c",
  full_name: "لونا اختبار",
  email: "luna.fihrist.test.20261206@example.com",
  tenants: [
    {
      id: "47f02b55-782b-4c74-9548-d2d71e98d2d4",
      name: "متجر اختبار لونا",
      slug: "mtjr-akhtbar-lwna",
      role_code: "owner",
    },
  ],
};

vi.mock("@/lib/api", () => ({
  api: vi.fn(() =>
    Promise.resolve({ status: "trialing", plan: { code: "starter", name: "Starter" } }),
  ),
  getTokens: () => ({ session: true }),
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user: TEST_USER, logout: vi.fn() }),
}));

describe("SettingsLayout account pill", () => {
  test("the pill shows the brand name, not the person's name or the email", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <MemoryRouter initialEntries={["/settings/billing/current-plan"]}>
          <SettingsLayout />
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(html).toContain("متجر اختبار لونا");
    expect(html).not.toContain("لونا اختبار");
    expect(html).not.toContain("luna.fihrist.test.20261206@example.com");
    expect(html).not.toContain("luna.fihrist.test.20261206");
  });
});
