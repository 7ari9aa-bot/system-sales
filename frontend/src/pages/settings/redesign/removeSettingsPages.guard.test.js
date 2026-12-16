/** HAMED 2026-12-11: «كل الإعدادات» + «سجل النشاط» are not sidebar pages.
 * HAMED 2026-12-16: every function gets its own independent page with no
 * crowding — approvals/history/all-keys are shop function pages
 * (/settings/shop/approvals|history|advanced), reached from the shop
 * page's function nav; the old addresses redirect to them. */
import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { REDESIGN_ADVANCED_ITEMS } from "@/components/settings/redesign/SettingsRedesignSidebar";
import { SETTINGS_REDESIGN_REDIRECTS, REDESIGN_ROUTES } from "@/components/settings/redesign/settingsRedesignRoutes";

const read = (p) => readFileSync(join(process.cwd(), "src", p), "utf8");

describe("removed settings pages", () => {
  test("sidebar nav has neither old page; function pages exist instead", () => {
    const tos = REDESIGN_ADVANCED_ITEMS.map((i) => i.to);
    expect(tos).not.toContain("/settings/all");
    expect(tos).not.toContain("/settings/advanced/activity");
    expect(REDESIGN_ROUTES).not.toContain("/settings/advanced/activity");
    expect(REDESIGN_ROUTES).toContain("/settings/shop/approvals");
    expect(REDESIGN_ROUTES).toContain("/settings/shop/history");
    expect(REDESIGN_ROUTES).toContain("/settings/shop/advanced");
  });
  test("old routes redirect to the independent function pages", () => {
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/all", to: "/settings/shop/advanced" });
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/advanced/activity", to: "/settings/shop/history" });
    const app = read("App.jsx");
    expect(app).toContain('path="/settings/all" element={<Navigate to="/settings/shop/advanced" replace />}');
    expect(app).toContain('path="/settings/advanced/activity" element={<Navigate to="/settings/shop/history" replace />}');
  });
  test("functions live on their own pages, owner-only, not folded on the shop page", () => {
    const shop = read("pages/settings/redesign/ShopSettings.jsx");
    expect(shop).toContain("ShopApprovalsPage");
    expect(shop).toContain("ShopHistoryPage");
    expect(shop).toContain("ShopAdvancedPage");
    expect(shop).not.toContain("SettingsHomeFolds");
    const sections = read("pages/settings/redesign/SettingsHomeSections.jsx");
    expect(sections).toContain("ChangeRequestList");
    expect(sections).toContain('id="shop-history"');
    expect(sections).toContain('id="shop-advanced"');
    expect(sections).toContain('roleCode === "owner"');
    expect(sections).toContain("pending_approval");
  });
});
