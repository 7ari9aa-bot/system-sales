/**
 * Failing-first: the redesign account page (حسابي).
 *
 * Independent function pages (2026-12-16): profile (name, phone, app
 * language, sign-out), security (password change, 2FA, screen lock),
 * devices, email change, owner policies/privacy, account closure — each
 * page renders its own function only.
 *
 * What must hold:
 * - 2FA is rendered as the backend reports it (TOTP authenticator app +
 *   backup codes). There is NO Pro gate in code and NO SMS provider wired,
 *   so no gate is invented and no phone-code flow is faked.
 * - Screen lock is the real `team.session_timeout_minutes` key (5/10/15/never).
 * - Language is the real app-language switch (localStorage salesos.lang),
 *   NOT the dead `organization.default_language` key.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AccountSettings, {
  changeAccountPassword,
  saveAccountField,
  SCREEN_LOCK_OPTIONS,
} from "./AccountSettings";

let registryState;
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));

let user;
let refreshUser;
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user, refreshUser, logout: vi.fn() }),
}));
vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));
vi.mock("@/hooks/useAvatarUpload", () => ({
  default: () => ({
    busy: false,
    pick: vi.fn(),
    remove: vi.fn(),
    inputRef: { current: null },
    error: "",
    notice: "",
  }),
}));

const ownerUser = {
  id: "u1",
  full_name: "Hamed Adel",
  email: "owner@example.com",
  email_verified: true,
  mfa_enabled: false,
  phone: "+20 100 123 4567",
  tenant_id: "t1",
  tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "owner" }],
};

beforeEach(() => {
  user = { ...ownerUser };
  refreshUser = vi.fn(() => Promise.resolve());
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

const render = (page = "profile") =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <AccountSettings page={page} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("AccountSettings (redesign)", () => {
  test("renders profile data: name, phone, email, role", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-account-name"');
    expect(html).toContain('data-testid="rd-account-phone"');
    expect(html).toContain("owner@example.com");
    expect(html).toMatch(/مالك|owner/i);
  });

  test("header identity leads with the brand name, same as the sidebar (#17)", () => {
    user = {
      ...ownerUser,
      full_name: "يبس بيس",
      email: "ybsbys43@gmail.com",
      tenants: [{ id: "t1", name: "Ybsbys43", slug: "ybsbys43", role_code: "owner" }],
    };
    const html = render();
    // Brand first (the header), person name only after it (secondary line /
    // editable field) — never the transliteration as the primary identity.
    expect(html.indexOf("Ybsbys43")).toBeGreaterThanOrEqual(0);
    expect(html.indexOf("Ybsbys43")).toBeLessThan(html.indexOf("يبس بيس"));
  });

  test("renders the app-language switch (Arabic/English)", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AccountSettings />
        </I18nProvider>
      </MemoryRouter>
    );
    expect(html).toContain('data-testid="rd-account-language"');
    expect(html).toMatch(/العربية/);
    expect(html).toMatch(/الإنجليزية/);
  });

  test("security page renders password change, 2FA and screen lock — and nothing else", () => {
    const html = render("security");
    expect(html).toContain('data-testid="rd-password-current"');
    expect(html).toContain('data-testid="rd-password-new"');
    expect(html).toContain('data-testid="rd-password-confirm"');
    expect(html).toContain('data-testid="rd-password-submit"');
    expect(html).toContain('data-testid="rd-mfa-status"');
    expect(html).toContain('data-testid="rd-screen-lock"');
    // One function per page: devices and profile do not crowd security.
    expect(html).not.toContain('data-testid="rd-devices"');
    expect(html).not.toContain('data-testid="rd-account-name"');
  });

  test("devices page renders signed-in devices only", () => {
    const html = render("devices");
    expect(html).toContain('data-testid="rd-devices"');
    expect(html).not.toContain('data-testid="rd-password-current"');
  });

  test("2FA shows no Pro gate and no phone-code flow", () => {
    const html = render("security");
    expect(html).not.toMatch(/Pro|احترافي|يتطلب خطة/);
    expect(html).not.toContain('data-testid="rd-mfa-sms"');
  });

  test("email change and account closure are separate pages", () => {
    const email = render("email");
    expect(email).toContain('data-testid="rd-email-change"');
    expect(email).not.toContain('data-testid="rd-account-closure"');
    const closure = render("closure");
    expect(closure).toContain('data-testid="rd-account-closure"');
    expect(closure).not.toContain('data-testid="rd-email-change"');
  });
});

describe("account quality guards (2026-12-08 browse)", () => {
  test("email change is collapsed until opened — no autofilled form on load", () => {
    const html = render("email");
    expect(html).toContain('data-testid="rd-email-change-open"');
    expect(html).not.toContain('name="new-email"');
    expect(html).not.toMatch(/مقفل للتعديل من هنا|read-only here/);
  });

  test("screen lock is a live control, not a dead disabled section", () => {
    const html = render("security");
    const lock = html.match(/<select[^>]*data-testid="rd-screen-lock"[^>]*>/);
    expect(lock).toBeTruthy();
    expect(lock[0]).not.toContain("disabled");
  });

  test("phone placeholder reads as an example and save buttons are labelled", () => {
    user = { ...ownerUser, phone: "" };
    const html = render();
    expect(html).toContain("e.g. 0100");
    expect(html).not.toContain('placeholder="+20');
    const phoneSave = html.match(/data-testid="rd-account-phone-save"[\s\S]*?<\/button>/);
    expect(phoneSave[0]).toMatch(/حفظ|Save/);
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

describe("account save helpers", () => {
  test("saveAccountField PATCHes /users/me with the one field", async () => {
    const api = vi.fn(() => Promise.resolve({ full_name: "Hamed" }));
    await saveAccountField(api, { full_name: "Hamed" });
    expect(api).toHaveBeenCalledWith("/users/me", {
      method: "PATCH",
      body: { full_name: "Hamed" },
    });
  });

  test("changeAccountPassword posts current + new and refuses a short password", async () => {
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

  test("a failed screen-lock save is shown, not swallowed (Review Team 3)", () => {
    registryState = { ...registryState, error: "تعذر حفظ قفل الشاشة" };
    expect(render("security")).toContain("تعذر حفظ قفل الشاشة");
  });
});
