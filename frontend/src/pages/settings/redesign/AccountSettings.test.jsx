/**
 * The redesign account page (حسابي): profile data + app language only.
 * Security lives in its own area (/settings/security, one function per
 * page — see SecuritySettings.test.jsx); this page links to it.
 * Language is the real app-language switch (localStorage salesos.lang),
 * NOT the dead `organization.default_language` key.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AccountSettings, { saveAccountField } from "./AccountSettings";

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

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <AccountSettings />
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

  test("security is a link to its own area, not sections crowding this page", () => {
    const html = render();
    expect(html).toContain('href="/settings/security"');
    expect(html).not.toContain('data-testid="rd-password-current"');
    expect(html).not.toContain('data-testid="rd-mfa-status"');
    expect(html).not.toContain('data-testid="rd-screen-lock"');
    expect(html).not.toContain('data-testid="rd-devices"');
    expect(html).not.toContain('data-testid="rd-email-change"');
  });

  test("renders sign-out and the account-closure danger zone", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-sign-out"');
    expect(html).toContain('data-testid="rd-account-closure"');
  });
});

describe("account quality guards (2026-12-08 browse)", () => {
  test("phone placeholder reads as an example and save buttons are labelled", () => {
    user = { ...ownerUser, phone: "" };
    const html = render();
    expect(html).toContain("e.g. 0100");
    expect(html).not.toContain('placeholder="+20');
    const phoneSave = html.match(/data-testid="rd-account-phone-save"[\s\S]*?<\/button>/);
    expect(phoneSave[0]).toMatch(/حفظ|Save/);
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

});
