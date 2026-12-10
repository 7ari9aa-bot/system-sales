import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

// HAMED 2026-12-10: B2B system — sign-out must not sit on the settings
// sidebar face; it belongs in the account page (profile chip target),
// like the dashboard profile menu.
describe("logout place guards", () => {
  test("settings sidebar has no sign-out row", () => {
    const s = read("./SettingsRedesignSidebar.jsx");
    expect(s).not.toContain("onLogout");
    expect(s).not.toContain("settings.layout.signOut");
    expect(s).not.toContain("LogOut");
  });
  test("settings layout does not plumb logout into the sidebar", () => {
    const s = read("./SettingsRedesignLayout.jsx");
    expect(s).not.toContain("onLogout");
    expect(s).not.toContain("handleLogout");
  });
  test("account page carries the discreet sign-out section", () => {
    const s = read("../../../pages/settings/redesign/AccountSettings.jsx");
    expect(s).toContain('data-testid="rd-sign-out"');
    expect(s).toContain("rd.account.signOut.title");
  });
});
