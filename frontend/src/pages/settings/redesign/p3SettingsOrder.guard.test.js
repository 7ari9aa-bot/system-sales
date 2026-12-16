/** P3 settings order guard (2026-12-16): no «متقدمة» group, merged
 * plan page, communication items consecutive, agent split by function,
 * shop page emptied. Source-level so a regression fails loudly. */
import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { REDESIGN_NAV_ITEMS } from "@/components/settings/redesign/SettingsRedesignSidebar";
import { SETTINGS_REDESIGN_REDIRECTS, REDESIGN_ROUTES } from "@/components/settings/redesign/settingsRedesignRoutes";

const read = (p) => readFileSync(join(process.cwd(), "src", p), "utf8");

describe("P3 settings order", () => {
  test("channels → agent → notifications are consecutive", () => {
    const tos = REDESIGN_NAV_ITEMS.map((i) => i.to);
    const at = tos.indexOf("/settings/channels");
    expect(tos.slice(at, at + 3)).toEqual([
      "/settings/channels",
      "/settings/agents",
      "/settings/notifications",
    ]);
  });
  test("no advanced group or route remains canonical", () => {
    const sidebar = read("components/settings/redesign/SettingsRedesignSidebar.jsx");
    expect(sidebar).not.toContain("rs-adv-toggle");
    for (const route of REDESIGN_ROUTES) expect(route).not.toContain("/advanced/");
    expect(REDESIGN_ROUTES).toContain("/settings/plan");
    expect(REDESIGN_ROUTES).toContain("/settings/einvoice");
    expect(REDESIGN_ROUTES).toContain("/settings/barcode");
  });
  test("old plan addresses redirect into the merged page", () => {
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/advanced/billing", to: "/settings/plan" });
    expect(SETTINGS_REDESIGN_REDIRECTS).toContainEqual({ from: "/settings/plans", to: "/settings/plan?tab=compare" });
  });
  test("agent is split into function pages", () => {
    const app = read("App.jsx");
    for (const page of ["index", "reply", "assistant", "shared"]) {
      expect(app).toContain(`<AgentSettings page="${page}" />`);
    }
  });
});
