/** HAMED 2026-12-11: «كل الإعدادات» + «سجل النشاط» are not pages any more.
 * Their unique functions moved to the main settings page; old routes redirect. */
import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { REDESIGN_ADVANCED_ITEMS } from "@/components/settings/redesign/SettingsRedesignSidebar";
import { SETTINGS_REDESIGN_REDIRECTS, REDESIGN_ROUTES } from "@/components/settings/redesign/settingsRedesignRoutes";

const read = (p) => readFileSync(join(process.cwd(), "src", p), "utf8");

describe("removed settings pages", () => {
  test("nav has neither page", () => {
    const tos = REDESIGN_ADVANCED_ITEMS.map((i) => i.to);
    expect(tos).not.toContain("/settings/all");
    expect(tos).not.toContain("/settings/advanced/activity");
    expect(REDESIGN_ROUTES).not.toContain("/settings/advanced/activity");
  });
  test("old routes redirect to the main settings sections", () => {
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/all", to: "/settings/shop#shop-advanced" });
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/advanced/activity", to: "/settings/shop#shop-history" });
    const app = read("App.jsx");
    expect(app).toContain('path="/settings/all" element={<Navigate to="/settings/shop#shop-advanced" replace />}');
    expect(app).toContain('path="/settings/advanced/activity" element={<Navigate to="/settings/shop#shop-history" replace />}');
  });
  test("functions live on the main settings page, owner-only", () => {
    const shop = read("pages/settings/redesign/ShopSettings.jsx");
    expect(shop).toContain("PendingApprovalsSection");
    expect(shop).toContain("SettingsHomeFolds");
    const sections = read("pages/settings/redesign/SettingsHomeSections.jsx");
    expect(sections).toContain("ChangeRequestList");
    expect(sections).toContain('id="shop-history"');
    expect(sections).toContain('id="shop-advanced"');
    expect(sections).toContain('roleCode === "owner"');
    expect(sections).toContain("pending_approval");
  });
});
