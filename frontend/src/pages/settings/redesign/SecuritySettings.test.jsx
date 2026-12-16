/**
 * Security (الأمان) — its own settings area, one function per page
 * (split out of the account page, 2026-12-16).
 *
 * What must hold:
 * - The home page is links only; each function renders alone on its page.
 * - 2FA is rendered as the backend reports it (TOTP authenticator app +
 *   backup codes). There is NO Pro gate in code and NO SMS provider
 *   wired, so no gate is invented and no phone-code flow is faked.
 * - Screen lock is the real `team.session_timeout_minutes` key
 *   (5/10/15/never), and a failed save is shown, not swallowed.
 * - Email change is collapsed until opened (no autofilled form on load).
 * - Shop security policies / customer privacy are owner-only.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import SecuritySettings, {
  changeAccountPassword,
  SCREEN_LOCK_OPTIONS,
} from "./SecuritySettings";

let registryState;
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));

let user;
let access;
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user, refreshUser: vi.fn(() => Promise.resolve()), logout: vi.fn() }),
}));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() => Promise.resolve(null)),
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ access }),
}));

beforeEach(() => {
  user = {
    id: "u1",
    full_name: "Hamed Adel",
    email: "owner@example.com",
    email_verified: true,
    mfa_enabled: false,
    tenant_id: "t1",
    tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "owner" }],
  };
  access = { roleCode: "owner" };
  registryState = {
    values: { "team.session_timeout_minutes": 10 },
    loading: false,
    loaded: true,
    error: "",
    savedKey: "",
    savingKey: "",
    saveKey: vi.fn(() => Promise.resolve()),
    setLocal: vi.fn(),
  };
});

const render = (section) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <SecuritySettings section={section} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("SecuritySettings (one function per page)", () => {
  test("the home page is links only — no function controls crowd it", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-security-functions"');
    for (const href of ["password", "two-factor", "screen-lock", "devices", "email", "policies", "privacy"]) {
      expect(html).toContain(`href="/settings/security/${href}"`);
    }
    expect(html).not.toContain('data-testid="rd-password-current"');
    expect(html).not.toContain('data-testid="rd-mfa-status"');
    expect(html).not.toContain('data-testid="rd-devices"');
  });

  test("password page renders only the password form", () => {
    const html = render("password");
    expect(html).toContain('data-testid="rd-password-current"');
    expect(html).toContain('data-testid="rd-password-new"');
    expect(html).toContain('data-testid="rd-password-confirm"');
    expect(html).toContain('data-testid="rd-password-submit"');
    expect(html).not.toContain('data-testid="rd-mfa-status"');
    expect(html).not.toContain('data-testid="rd-screen-lock"');
  });

  test("two-factor page renders 2FA with no Pro gate and no phone-code flow", () => {
    const html = render("two-factor");
    expect(html).toContain('data-testid="rd-mfa-status"');
    expect(html).not.toMatch(/Pro|احترافي|يتطلب خطة/);
    expect(html).not.toContain('data-testid="rd-mfa-sms"');
    expect(html).not.toContain('data-testid="rd-password-current"');
  });

  test("screen lock is a live control, not a dead disabled section", () => {
    const html = render("screen-lock");
    const lock = html.match(/<select[^>]*data-testid="rd-screen-lock"[^>]*>/);
    expect(lock).toBeTruthy();
    expect(lock[0]).not.toContain("disabled");
  });

  test("a failed screen-lock save is shown, not swallowed", () => {
    registryState = { ...registryState, error: "تعذر حفظ قفل الشاشة" };
    expect(render("screen-lock")).toContain("تعذر حفظ قفل الشاشة");
  });

  test("devices page renders the signed-in devices", () => {
    const html = render("devices");
    expect(html).toContain('data-testid="rd-devices"');
    expect(html).not.toContain('data-testid="rd-password-current"');
  });

  test("email change is collapsed until opened — no autofilled form on load", () => {
    const html = render("email");
    expect(html).toContain('data-testid="rd-email-change"');
    expect(html).toContain('data-testid="rd-email-change-open"');
    expect(html).not.toContain('name="new-email"');
  });

  test("policies, privacy and screen lock are owner-only, on the index and on their pages", () => {
    access = { roleCode: "cashier" };
    const index = render();
    expect(index).not.toContain('href="/settings/security/policies"');
    expect(index).not.toContain('href="/settings/security/privacy"');
    expect(index).not.toContain('href="/settings/security/screen-lock"');
    // Personal functions stay linked for every member.
    expect(index).toContain('href="/settings/security/password"');
    for (const section of ["policies", "privacy", "screen-lock"]) {
      const html = render(section);
      expect(html, section).toContain('data-testid="rd-security-owner-only"');
      expect(html, section).not.toContain('data-testid="rd-security-policies"');
      expect(html, section).not.toContain('data-testid="rd-customer-privacy"');
      expect(html, section).not.toContain('data-testid="rd-screen-lock"');
    }
  });

  test("an unknown section falls back to the index, never a blank page", () => {
    expect(render("bogus")).toContain('data-testid="rd-security-functions"');
  });
});

describe("screen lock options", () => {
  test("5/10/15 minutes, and never (0 = no limit, the key's own meaning)", () => {
    expect(SCREEN_LOCK_OPTIONS).toEqual([
      { minutes: 5, label: "5" },
      { minutes: 10, label: "10" },
      { minutes: 15, label: "15" },
      { minutes: 0, label: "never" },
    ]);
  });
});

describe("changeAccountPassword", () => {
  test("posts current + new and refuses a short password", async () => {
    const api = vi.fn(() => Promise.resolve({}));
    await changeAccountPassword(api, { current: "old-pass-1", next: "new-pass-123" });
    expect(api).toHaveBeenCalledWith("/auth/password/change", {
      method: "POST",
      body: { current_password: "old-pass-1", new_password: "new-pass-123" },
    });
    await expect(
      changeAccountPassword(api, { current: "old-pass-1", next: "short" })
    ).rejects.toThrow(/8/);
    expect(api).toHaveBeenCalledTimes(1);
  });
});
