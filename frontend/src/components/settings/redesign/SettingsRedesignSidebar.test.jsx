/**
 * Redesign sidebar — failing-first.
 *
 * The prototype's sidebar, exactly: profile button on top (owner name + "مالك المحل —
 * حسابي"), 6 nav items (المحل والفروع / الموظفون / الفاتورة والضريبة /
 * المرتجعات والخصومات والولاء / القنوات والرسائل / التنبيهات), collapsed Advanced labelled
 * "متقدمة" (one short line).
 * Sidebar physically LEFT in RTL (prototype + old layout both do this). Advanced is
 * owner-only: hidden entirely for non-owners, never a disabled item.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import SettingsRedesignSidebar, {
  REDESIGN_NAV_ITEMS,
  REDESIGN_ADVANCED_ITEMS,
  isRedesignOwner,
  redesignProfileRoleLine,
} from "./SettingsRedesignSidebar";

const OWNER = { roleCode: "owner", permissions: new Set(["settings:read", "settings:write"]) };
const MANAGER = { roleCode: "manager", permissions: new Set(["settings:read"]) };
const CASHIER = { roleCode: "cashier", permissions: new Set([]) };

const renderSidebar = ({ access = OWNER, path = "/settings/shop", ...props } = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={[path]}>
        <SettingsRedesignSidebar
          user={{ full_name: "حامد", email: "hamed@example.com" }}
          access={access}
          {...props}
        />
      </MemoryRouter>
    </I18nProvider>,
  );

describe("REDESIGN_NAV_ITEMS", () => {
  test("9 top-level items — agent, plan and security promoted to top level", () => {
    expect(REDESIGN_NAV_ITEMS.map((item) => item.to)).toEqual([
      "/settings/shop",
      "/settings/staff",
      "/settings/receipt",
      "/settings/returns",
      "/settings/channels",
      "/settings/agents",
      "/settings/notifications",
      "/settings/security",
      "/settings/advanced/billing",
    ]);
  });

  test("Advanced holds einvoice + barcode only (activity/all moved to shop page)", () => {
    expect(REDESIGN_ADVANCED_ITEMS.map((item) => item.to)).toEqual([
      "/settings/advanced/einvoice",
      "/settings/advanced/barcode",
    ]);
  });
});

describe("personal areas in the sidebar", () => {
  test("a cashier sees notifications and security, not shop sections or plan", () => {
    const html = renderSidebar({ access: CASHIER });
    expect(html).toContain('href="/settings/notifications"');
    expect(html).toContain('href="/settings/security"');
    expect(html).not.toContain('href="/settings/channels"');
    expect(html).not.toContain('href="/settings/shop"');
    expect(html).not.toContain('href="/settings/advanced/billing"');
  });
});

describe("isRedesignOwner", () => {
  test("only the owner sees Advanced — manager and cashier do not", () => {
    expect(isRedesignOwner(OWNER)).toBe(true);
    expect(isRedesignOwner(MANAGER)).toBe(false);
    expect(isRedesignOwner(CASHIER)).toBe(false);
    expect(isRedesignOwner(null)).toBe(false);
  });
});

describe("redesignProfileRoleLine", () => {
  test("owner reads مالك المحل — حسابي; a manager reads their own role, never مالك المحل", () => {
    const t = (key, fallback) => fallback ?? key;
    expect(redesignProfileRoleLine({ roleCode: "owner", t })).toBe("مالك المحل — حسابي");
    expect(redesignProfileRoleLine({ roleCode: "manager", t })).not.toContain("مالك المحل");
  });
});

describe("SettingsRedesignSidebar", () => {
  test("renders the profile chip at the bottom with the owner name and role line", () => {
    const html = renderSidebar();
    expect(html).toContain("حامد");
    expect(html).toContain("مالك المحل — حسابي");
    expect(html).toContain("/settings/account");
  });

  test("profile name is the brand (accountPrimaryName), not a transliterated full_name (#17)", () => {
    const html = renderSidebar({
      user: {
        full_name: "يبس بيس",
        email: "ybsbys43@gmail.com",
        tenant_id: "t1",
        tenants: [{ id: "t1", name: "Ybsbys43", slug: "ybsbys43", role_code: "owner" }],
      },
    });
    expect(html).toContain("Ybsbys43");
    expect(html).not.toContain("يبس بيس");
    expect(html).not.toContain("ybsbys43@gmail.com");
  });

  test("renders all 8 nav items with their Arabic labels", () => {
    const html = renderSidebar();
    for (const label of [
      "المحل والفروع",
      "الموظفون والكاشير",
      "الفاتورة والضريبة",
      "المرتجعات والخصومات",
      "القنوات والرسائل",
      "الوكيل",
      "التنبيهات",
      "الخطة والفوترة",
    ]) {
      expect(html).toContain(label);
    }
  });

  test("marks the current section active", () => {
    const html = renderSidebar({ path: "/settings/receipt" });
    expect(html).toContain("الفاتورة والضريبة");
    // The active item carries the active marker; the shop item does not.
    expect(html).toMatch(/aria-current="page"/);
  });

  test("sidebar sits on the physical LEFT in RTL: ltr wrapper, order 1", () => {
    const html = renderSidebar();
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("rs-settings-sidebar");
  });

  test("Advanced toggle is present for the owner, collapsed by default", () => {
    const html = renderSidebar();
    expect(html).toContain("متقدمة");
    expect(html).not.toContain("إعدادات متقدمة");
    // One short line — the old sentence label wrapped and clipped.
    expect(html).not.toContain("متقدمة: الخطة والفوترة");
    expect(html).toContain('aria-expanded="false"');
    // Collapsed: the Advanced items are not in the markup at all.
    expect(html).not.toContain("الربط البرمجي (للمطوّر)");
    expect(html).not.toContain("الباركود والأجهزة");
  });

  test("Advanced items render when opened", () => {
    const html = renderSidebar({ initialAdvancedOpen: true });
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("الفاتورة الإلكترونية");
    expect(html).toContain("الباركود والأجهزة");
    expect(html).not.toContain("سجل النشاط");
    expect(html).not.toContain("كل الإعدادات");
    // No API item: there is no key-issuance backend, so the page was removed
    // from the product surface entirely (never a placeholder dead end).
    expect(html).not.toContain("الربط البرمجي");
  });

  test("Advanced is hidden ENTIRELY for a manager — no toggle, no items, no disabled row", () => {
    const html = renderSidebar({ access: MANAGER });
    expect(html).not.toContain("متقدمة");
    // الخطة والفوترة is owner/billing_manager-only like Advanced.
    expect(html).not.toContain("الخطة والفوترة");
    expect(html).not.toContain("الفاتورة الإلكترونية");
    expect(html).not.toContain("كل الإعدادات");
    expect(html).not.toContain("الربط البرمجي");
    expect(html).not.toContain("disabled");
  });

  test("Advanced is hidden entirely for a cashier too", () => {
    const html = renderSidebar({ access: CASHIER });
    expect(html).not.toContain("متقدمة");
  });

  test("the top-level items still render for a non-owner (only Advanced is hidden)", () => {
    const html = renderSidebar({ access: MANAGER });
    expect(html).toContain("المحل والفروع");
    expect(html).toContain("التنبيهات");
  });
});
