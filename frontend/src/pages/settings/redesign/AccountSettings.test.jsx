/**
 * Failing-first: the redesign account page (حسابي).
 *
 * Independent function pages (2026-12-16): profile (name, phone, app
 * language, sign-out) and account closure are separate pages. Security
 * (password, 2FA, screen lock, devices, email, owner policies/privacy)
 * is its own area (/settings/security, PR #378) — it must NOT render
 * here, so there is exactly one security home.
 *
 * Language is the real app-language switch (localStorage salesos.lang),
 * NOT the dead `organization.default_language` key.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AccountSettings, { saveAccountField } from "./AccountSettings";

let user;
let refreshUser;
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user, refreshUser, logout: vi.fn() }),
}));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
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

  test("closure is its own page; profile carries no closure or security forms", () => {
    const closure = render("closure");
    expect(closure).toContain('data-testid="rd-account-closure"');
    expect(closure).not.toContain('data-testid="rd-account-name"');
    const profile = render();
    expect(profile).not.toContain('data-testid="rd-account-closure"');
    expect(profile).not.toContain('data-testid="rd-password-current"');
    expect(profile).not.toContain('data-testid="rd-devices"');
    // The plain nav door to the security area is present.
    expect(profile).toContain('href="/settings/security"');
    expect(profile).toContain('href="/settings/account/closure"');
  });

  test("an unknown page prop falls back to profile, never a blank page", () => {
    expect(render("security")).toContain('data-testid="rd-account-name"');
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
