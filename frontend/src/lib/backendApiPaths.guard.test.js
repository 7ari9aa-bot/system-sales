/* eslint-disable no-undef -- the vitest runner is Node, not the browser bundle */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// حارس المسارات (F-F-001..004): كل شاشة هنا كانت بتنادي مسار مش موجود في الخادم، فالشاشة
// بترجع 404 أو فاضية. الاختبار بيقرا المصدر ويثبت إن الشاشة بتنادي المسار اللي الـrouter
// بيسجّله فعلاً، مش المسار اللي حد افتكره.
const read = (p) => readFileSync(resolve(process.cwd(), p), "utf8");

describe("settings screens call the paths the backend registers", () => {
  it("automation reads /workflows, not /automation (automation/router.py prefix)", () => {
    const panels = read("src/components/settings/AutomationPanels.jsx");
    expect(panels).toContain('api("/workflows")');
    expect(panels).toContain("`/workflows/${w.id}/executions`");
    expect(panels).not.toMatch(/api\(\s*"\/automation"/);
    expect(panels).not.toMatch(/`\/automation\//);

    const section = read("src/pages/settings/SettingsSection.jsx");
    expect(section).toContain('endpoint="/workflows"');
    expect(section).not.toContain('endpoint="/automation"');
  });

  it("the apparel options panel reads /apparel/options (catalog/routers/apparel.py)", () => {
    const src = read("src/components/settings/ApparelOptionsPanel.jsx");
    expect(src).toContain('api("/apparel/options")');
    expect(src).not.toContain("/catalog/apparel/options");
  });

  it("the categories panel reads /categories (catalog/routers/taxonomy.py)", () => {
    const src = read("src/components/settings/CategoriesPanel.jsx");
    expect(src).toContain('api("/categories")');
    expect(src).not.toContain("/catalog/categories");
  });

  it("team access lists branches through their workspace, never a flat /hierarchy/locations", () => {
    const src = read("src/pages/settings/team/TeamAccessSection.jsx");
    expect(src).toContain('api("/hierarchy/workspaces")');
    expect(src).toContain("/hierarchy/workspaces/${workspace.id}/locations");
    expect(src).not.toMatch(/api\(\s*"\/hierarchy\/locations"\s*\)/);
  });
});

describe("a failed settings load is an error, not a spinner", () => {
  it("ShopPolicySettings tests the failure before the not-loaded-yet guard (F-F-010)", () => {
    const src = read("src/cashier/components/settings/ShopPolicySettings.jsx");
    const errorAt = src.indexOf("if (loadError)");
    const loadingAt = src.indexOf("if (isLoading || !draft)");
    expect(errorAt, "the error branch must exist").toBeGreaterThan(-1);
    expect(loadingAt, "the loading branch must exist").toBeGreaterThan(-1);
    expect(errorAt, "loadError must be tested before the spinner guard").toBeLessThan(loadingAt);
  });
});

describe("voiding an expense asks for the code the server asks for", () => {
  it("the void action is gated by inventory:write, the post action by orders:write (F-F-012)", () => {
    const src = read("src/cashier/routes/_authed/expenses.jsx");
    expect(src).toContain('import { INVENTORY_WRITE, ORDERS_WRITE');
    expect(src).toContain("mayWrite(access, INVENTORY_WRITE)");
    expect(src).toMatch(/onVoid:[\s\S]{0,200}!canVoid/);
  });
});
