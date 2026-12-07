/**
 * The profile page is the signed-in person's own profile (2026-12-07).
 *
 * An owner sees the owner's profile and an employee sees the employee's profile: the
 * name, the workspace and the role label all come from the signed-in account, never
 * from another member's row. The preferences page is gone, so the profile links
 * nowhere to it.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ProfileSettings from "./ProfileSettings";

let user;
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user, refreshUser: vi.fn() }),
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
  tenant_id: "t1",
  tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "owner" }],
};

const cashierUser = {
  id: "u2",
  full_name: "Sara Cashier",
  email: "cashier@example.com",
  tenant_id: "t1",
  tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "cashier" }],
};

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <ProfileSettings />
      </I18nProvider>
    </MemoryRouter>
  );

describe("ProfileSettings (role-aware)", () => {
  test("an owner sees their own name and the Owner role", () => {
    user = ownerUser;
    const html = render();
    expect(html).toContain("Hamed Adel");
    expect(html).toContain("Cairo Shop");
    expect(html).toContain("Owner");
    expect(html).not.toContain("Cashier");
  });

  test("an employee sees their own name and their own role, not the owner's", () => {
    user = cashierUser;
    const html = render();
    expect(html).toContain("Sara Cashier");
    expect(html).toContain("Cashier");
    expect(html).not.toContain("Hamed Adel");
    expect(html).not.toContain("Owner");
  });

  test("the profile does not link to the deleted preferences page", () => {
    user = ownerUser;
    const html = render();
    expect(html).not.toContain("/settings/preferences");
  });
});
