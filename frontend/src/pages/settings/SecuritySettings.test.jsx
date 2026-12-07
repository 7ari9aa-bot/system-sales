/**
 * SecuritySettings page — the page must mount inside the dashboard tree.
 *
 * 2026-12-07, live on production: /settings/security crashed full-page with
 * "useI18n must be used within LanguageProvider" and the crash survived a
 * reload. The page called the MARKETING i18n hook (@/lib/marketing-i18n),
 * whose LanguageProvider wraps only the marketing and auth routes in App.jsx
 * — the dashboard tree never mounts it. The app i18n hook (@/lib/i18n) is
 * what the dashboard provides (I18nProvider wraps the whole app), so the
 * page must read its locale from there, like SignedInDevicesCard on the
 * same page already does.
 *
 * The render below mirrors the real dashboard tree on purpose: MemoryRouter
 * + app I18nProvider and NO marketing LanguageProvider. If the page ever
 * reaches for the marketing hook again, this test fails with the exact
 * production error instead of silently passing under a provider the
 * dashboard does not have.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";

vi.mock("@/lib/api", () => ({
  api: vi.fn(async () => []),
  apiUrl: (path) => `https://api.test${path}`,
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "u1",
      email: "owner@example.com",
      email_verified: true,
      mfa_enabled: false,
    },
    refreshUser: vi.fn(),
    logout: vi.fn(),
  }),
}));

import SecuritySettings from "./SecuritySettings";

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <SecuritySettings />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("SecuritySettings", () => {
  it("mounts inside the dashboard tree without a marketing LanguageProvider", () => {
    const out = render();
    // the password card and the email-change card are both on the page
    expect(out).toContain('data-testid="password-change-form"');
    expect(out).toContain('data-testid="password-submit"');
    expect(out).toContain('id="new-email"');
    expect(out).toContain('data-testid="login-method-email"');
  });

  it("renders the email-change copy in the app language, not the marketing locale", () => {
    const out = render();
    // I18nProvider defaults to English here; the card title must follow it.
    expect(out).toContain("Change the account email");
  });
});
