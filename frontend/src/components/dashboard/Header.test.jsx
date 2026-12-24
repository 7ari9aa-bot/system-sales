/**
 * The dashboard topbar greeting greets the STORE, not the email
 * (HAMED, 2026-12-07). It used to render the person's full_name, else the
 * email local part with separators turned into spaces
 * ("luna fihrist test 20261206") — the email, dressed up.
 *
 * Failing-first: written before the fix, against the unfixed code.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import Header from "./Header";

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

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user: TEST_USER }),
  useOptionalAuth: () => ({ user: TEST_USER }),
}));

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() => Promise.resolve([])),
  apiCached: vi.fn(() => Promise.resolve([])),
}));

vi.mock("@/hooks/useUsageSummary", () => ({ default: () => null }));

describe("Header greeting", () => {
  test("the greeting names the brand, not the email local part", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <MemoryRouter initialEntries={["/dashboard"]}>
          <Header onMenu={vi.fn()} />
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(html).toContain("متجر اختبار لونا");
    expect(html).not.toContain("luna.fihrist.test.20261206@example.com");
    expect(html).not.toContain("luna fihrist test 20261206");
  });
});
