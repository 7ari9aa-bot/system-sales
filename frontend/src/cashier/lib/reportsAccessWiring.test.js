import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { REPORTS_ACCESS_KEYS } from "@/cashier/components/settings/ReportsAccessSettings";

// Whether a manager sees cost and profit is the shop owner's call, kept on the server. The screen
// is JSX the test setup cannot render, so the links are guarded at the source: a broken one leaves
// the owner with a setting no screen can change.
//
// Phase 2: the legacy wrapper that used to render the switch (PosSettings) is gone — the key's
// single editor is the registry-driven Center page analytics/reports, so the guard pins the
// registry home and the manifest (the reports tab is a real page now, not a link-away).
const read = (rel) => readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");
const screen = read("cashier/components/settings/ReportsAccessSettings.jsx");
const registry = readFileSync(new URL("../../../../backend/app/modules/settings/registry.py", import.meta.url), "utf8");
const manifest = read("components/settings/settingsManifest.js");

describe("the owner's switch for who sees cost and profit", () => {
  it("asks for exactly the key the server registers, in the business domain", () => {
    expect(REPORTS_ACCESS_KEYS).toEqual(["reports.managers_see_profit"]);
    expect(registry).toContain('key="reports.managers_see_profit"');
    expect(screen).toMatch(/domain="business"/);
    expect(screen).toMatch(/keys=\{REPORTS_ACCESS_KEYS\}/);
  });

  it("is a setting the server enforces, so the settings engine will list it", () => {
    const enforced = registry.slice(registry.indexOf("ENFORCED_KEYS"));
    expect(enforced).toContain('"reports.managers_see_profit"');
  });

  it("is on the one settings page that edits it, the analytics reports page", () => {
    expect(registry).toContain('"reports.managers_see_profit": "analytics/reports"');
    // ...and the page is a real settings page, not a link-away to the cashier module.
    expect(manifest).not.toContain('"reports": "/cashier/reports"');
  });

  it("tells the owner the cashier never sees it, whatever the switch says", () => {
    expect(screen).toMatch(/الكاشير لا يراه أبدًا/);
  });
});
