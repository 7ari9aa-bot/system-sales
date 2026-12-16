/**
 * Redesign layout — failing-first.
 *
 * The new settings shell: sidebar physically LEFT in RTL + content column, search at the
 * top on every screen, the access guard kept from the old layout (cashiers never see the
 * shop sections; /settings/account stays personal). /settings/agents and /settings/all
 * render inside the new chrome but are not in the sidebar (agents stays linked from
 * /sales-assistant).
 */
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { SettingsAccessContext } from "@/components/settings/SettingsAccessContext";
import { canSeeSection } from "@/lib/settingsAccess";
import SettingsRedesignLayout, {
  SettingsRedesignLayoutBody,
  redesignSectionForPath,
} from "./SettingsRedesignLayout";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() => Promise.resolve({ status: "trialing", plan: { code: "starter", name: "Starter" } })),
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "u1", full_name: "حامد", email: "hamed@example.com" },
    logout: vi.fn(),
  }),
}));

const OWNER = { roleCode: "owner", permissions: new Set(["settings:read", "settings:write"]) };
const MANAGER = { roleCode: "manager", permissions: new Set(["settings:read"]) };
const CASHIER = { roleCode: "cashier", permissions: new Set([]) };

const accessValue = (access) => ({
  access,
  loading: false,
  failed: false,
  canSee: (section) => canSeeSection(access, section),
  canWrite: access ? access.permissions.has("settings:write") : null,
  can: (permission) => (access ? access.permissions.has(permission) : null),
});

const renderBody = ({ access = OWNER, path = "/settings/shop" } = {}) =>
  renderToString(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={[path]}>
        <SettingsAccessContext.Provider value={accessValue(access)}>
          <Routes>
            <Route element={<SettingsRedesignLayoutBody />}>
              <Route path="/settings/shop" element={<div>SHOP PAGE</div>} />
              <Route path="/settings/account" element={<div>ACCOUNT PAGE</div>} />
              <Route path="/settings/agents" element={<div>AGENTS PAGE</div>} />
            </Route>
          </Routes>
        </SettingsAccessContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );

describe("redesignSectionForPath", () => {
  test("redesign shop routes are settings:read sections; account is personal", () => {
    for (const path of [
      "/settings/shop",
      "/settings/staff",
      "/settings/receipt",
      "/settings/returns",
      "/settings/channels",
      "/settings/channels/manual-connect",
      "/settings/notifications/events",
    ]) {
      expect(redesignSectionForPath(path)).toEqual({ permission: "settings:read" });
    }
    expect(redesignSectionForPath("/settings/account")).toEqual({ personal: true });
    expect(redesignSectionForPath("/settings/account/closure")).toEqual({ personal: true });
    // Security is its own personal area (#378); its owner pages are not.
    expect(redesignSectionForPath("/settings/security")).toEqual({ personal: true });
    expect(redesignSectionForPath("/settings/security/password")).toEqual({ personal: true });
    for (const path of [
      "/settings/security/policies",
      "/settings/security/privacy",
      "/settings/shop/approvals",
      "/settings/shop/history",
      "/settings/shop/advanced",
      "/settings/shop/hours",
    ]) {
      const expected = path.endsWith("/hours")
        ? { permission: "settings:read" }
        : { permission: "settings:read", roles: ["owner"] };
      expect(redesignSectionForPath(path), path).toEqual(expected);
    }
    // Personal notification functions stay open to every member; the
    // store event keys and tenant security policy do not.
    for (const path of ["/settings/notifications", "/settings/notifications/delivery", "/settings/notifications/sounds", "/settings/notifications/quiet-hours", "/settings/notifications/test"]) {
      expect(redesignSectionForPath(path), path).toEqual({ personal: true });
    }
    for (const path of ["/settings/security/screen-lock", "/settings/security/policies", "/settings/security/privacy"]) {
      expect(redesignSectionForPath(path), path).toEqual({ permission: "settings:read", roles: ["owner"] });
    }
    // v2: agent + كل الإعدادات are nav items, guarded like shop routes.
    expect(redesignSectionForPath("/settings/agents")).toEqual({ permission: "settings:read" });
    expect(redesignSectionForPath("/settings/advanced/activity")).toEqual({ permission: "settings:read", roles: ["owner"] });
    // Advanced is owner-only in the guard, not just hidden in nav;
    // billing also admits billing_manager (old manifest roles).
    expect(redesignSectionForPath("/settings/advanced/barcode")).toEqual({ permission: "settings:read", roles: ["owner"] });
    expect(redesignSectionForPath("/settings/advanced/billing")).toEqual({ permission: "settings:read", roles: ["owner", "billing_manager"] });
    expect(redesignSectionForPath("/dashboard")).toBeNull();
  });

  test("function subpages keep their area's guard (one function, one page)", () => {
    for (const path of [
      "/settings/staff/pin",
      "/settings/staff/permissions",
      "/settings/receipt/tax",
      "/settings/receipt/payments",
      "/settings/returns/discounts",
      "/settings/returns/deposit",
      "/settings/agents/assistant",
      "/settings/agents/console",
    ]) {
      expect(redesignSectionForPath(path), path).toEqual({ permission: "settings:read" });
    }
    // Billing subpages keep owner + billing_manager, not owner-only Advanced.
    expect(redesignSectionForPath("/settings/advanced/billing/invoices")).toEqual({
      permission: "settings:read",
      roles: ["owner", "billing_manager"],
    });
    expect(redesignSectionForPath("/settings/advanced/billing/renewal")).toEqual({
      permission: "settings:read",
      roles: ["owner", "billing_manager"],
    });
    expect(redesignSectionForPath("/settings/advanced/einvoice/defaults")).toEqual({
      permission: "settings:read",
      roles: ["owner"],
    });
    expect(redesignSectionForPath("/settings/advanced/barcode/devices")).toEqual({
      permission: "settings:read",
      roles: ["owner"],
    });
  });

  test("the guard denies a cashier the shop sections but not their own account", () => {
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/shop"))).toBe(false);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/account"))).toBe(true);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/security/password"))).toBe(true);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/notifications/sounds"))).toBe(true);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/notifications/events"))).toBe(false);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/channels"))).toBe(false);
    expect(canSeeSection(MANAGER, redesignSectionForPath("/settings/security/policies"))).toBe(false);
    expect(canSeeSection(MANAGER, redesignSectionForPath("/settings/security/screen-lock"))).toBe(false);
    expect(canSeeSection(OWNER, redesignSectionForPath("/settings/security/screen-lock"))).toBe(true);
    expect(canSeeSection(MANAGER, redesignSectionForPath("/settings/shop"))).toBe(true);
    // Owner-only function pages refuse a manager by direct address too.
    expect(canSeeSection(MANAGER, redesignSectionForPath("/settings/shop/approvals"))).toBe(false);
    expect(canSeeSection(MANAGER, redesignSectionForPath("/settings/security/policies"))).toBe(false);
    expect(canSeeSection(CASHIER, redesignSectionForPath("/settings/security/password"))).toBe(true);
  });
});

describe("SettingsRedesignLayoutBody", () => {
  test("renders the new sidebar (6 items + profile) and the search on every screen", () => {
    const html = renderBody();
    expect(html).toContain("المحل والفروع");
    expect(html).toContain("التنبيهات");
    expect(html).toContain("حامد");
    expect(html).toContain("ابحث في الإعدادات…");
    expect(html).toContain("SHOP PAGE");
  });

  test("the content column is RTL while the sidebar stays physically left", () => {
    const html = renderBody();
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("rs-settings-sidebar");
    expect(html).toContain('data-settings-content');
  });

  test("content uses the 1180 column; search lives in the sidebar (round 4)", () => {
    const html = renderBody();
    expect(html).not.toContain("max-w-[1060px]");
    expect(html).toContain("rs-settings-content");
    expect(html).toContain("rs-search-shell");
    expect(html).not.toContain("rs-settings-header");
  });

  test("a cashier opening a shop section sees the denied card, not the page", () => {
    const html = renderBody({ access: CASHIER, path: "/settings/shop" });
    expect(html).not.toContain("SHOP PAGE");
    expect(html).toContain("غير مسموح لك بهذا القسم");
  });

  test("a cashier CAN open their own account page (personal, as before)", () => {
    const html = renderBody({ access: CASHIER, path: "/settings/account" });
    expect(html).toContain("ACCOUNT PAGE");
  });

  test("v2: agents is a top-level sidebar item (الوكيل)", () => {
    const html = renderBody({ path: "/settings/agents" });
    expect(html).toContain("AGENTS PAGE");
    expect(html).toContain('href="/settings/agents"');
    expect(html).toContain("الوكيل");
  });
});

describe("SettingsRedesignLayout (provider wrapper)", () => {
  test("while access is loading it shows the checking state, not a guessed sidebar", () => {
    const html = renderToString(
      <I18nProvider forceLang="ar">
        <MemoryRouter initialEntries={["/settings/shop"]}>
          <Routes>
            <Route element={<SettingsRedesignLayout />}>
              <Route path="/settings/shop" element={<div>SHOP PAGE</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(html).toContain("جارٍ التحقق من صلاحيتك…");
    expect(html).not.toContain("SHOP PAGE");
  });
});
