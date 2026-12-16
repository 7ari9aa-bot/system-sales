/** P3 (2026-12-16): approvals / activity log / registry editor are
 * their own pages; the shop page only links to them. Old addresses
 * (/settings/all, /settings/advanced/activity) redirect to the pages. */
import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { SETTINGS_REDESIGN_REDIRECTS, REDESIGN_ROUTES } from "@/components/settings/redesign/settingsRedesignRoutes";

const read = (p) => readFileSync(join(process.cwd(), "src", p), "utf8");

describe("shop page emptied into function pages", () => {
  test("the three functions are real routes", () => {
    for (const route of ["/settings/approvals", "/settings/activity", "/settings/registry"]) {
      expect(REDESIGN_ROUTES).toContain(route);
    }
  });
  test("old routes redirect to the function pages", () => {
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/all", to: "/settings/registry" });
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/advanced/activity", to: "/settings/activity" });
    const app = read("App.jsx");
    expect(app).toContain('path="/settings/all" element={<Navigate to="/settings/registry" replace />}');
    expect(app).toContain('path="/settings/advanced/activity" element={<Navigate to="/settings/activity" replace />}');
  });
  test("shop page links out instead of stacking the functions", () => {
    const shop = read("pages/settings/redesign/ShopSettings.jsx");
    expect(shop).toContain("ShopRelatedLinks");
    expect(shop).not.toContain("PendingApprovalsSection");
    expect(shop).not.toContain("SettingsHomeFolds");
    const sections = read("pages/settings/redesign/SettingsHomeSections.jsx");
    expect(sections).toContain("/settings/approvals");
    expect(sections).toContain("/settings/activity");
    expect(sections).toContain("/settings/registry");
    const approvals = read("pages/settings/redesign/ApprovalsSettings.jsx");
    expect(approvals).toContain("ChangeRequestList");
    expect(approvals).toContain("pending_approval");
  });
});
