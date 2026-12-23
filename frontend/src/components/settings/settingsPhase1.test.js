import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

import {
  SETTINGS_NAV_ROUTES,
  SETTINGS_UNLISTED_SCREENS,
} from "@/components/settings/settingsManifest";

/**
 * Phase 1 (quick wins) — the dead links, the orphan file, the unreachable routes and the
 * empty export page (map D8/D9). Static checks, in the same style as settingsManifest.test.js:
 * the failure is a wrong address in source, so the source is the evidence.
 *
 * Each assertion below failed on main 08ae13b2 and passes with the fix; a regression re-adds
 * the dead address and fails here before any user clicks it.
 */
const SRC = (rel) => fs.readFileSync(path.resolve(__dirname, rel), "utf8");

describe("settings phase 1 — dead links and unreachable routes (D8)", () => {
  it("the old SettingsLayout is deleted; the redesign layout owns /settings", () => {
    expect(fs.existsSync(path.resolve(__dirname, "./SettingsLayout.jsx"))).toBe(false);
    const app = SRC("../../App.jsx");
    expect(app).toContain('<Route path="/settings/profile" element={<Navigate to="/settings/account" replace />} />');
  });

  it("the recipients card is gone with the notification pages; the unified page is /settings/notifications", () => {
    // The five section-16 notification pages are deleted (2026-12-07), so the
    // recipients card that linked to the personal page is gone with them — and
    // the dead /settings/my-account/notifications address must not survive in
    // either place. The one notifications page lives at /settings/notifications.
    expect(fs.existsSync(path.resolve(__dirname, "./NotificationCenterSettings.jsx"))).toBe(false);
    const app = SRC("../../App.jsx");
    expect(app).toContain('<Route path="/settings/notifications"');
    expect(app).not.toContain("/settings/my-account/notifications");
  });

  it("the orphan pages/Settings.jsx is gone — nothing imported it", () => {
    expect(fs.existsSync(path.resolve(__dirname, "../../pages/Settings.jsx"))).toBe(false);
  });

  it("the agents page has a sidebar entry and is no longer an unlisted screen", () => {
    expect(SETTINGS_NAV_ROUTES).toContain("/settings/agents");
    expect(SETTINGS_UNLISTED_SCREENS.map((screen) => screen.to)).not.toContain(
      "/settings/agents"
    );
  });

  it("the usage page is served and linked from the billing section", () => {
    const app = SRC("../../App.jsx");
    expect(app).toContain('<Route path="/settings/usage"');
    const billing = SRC("./BillingPanels.jsx");
    expect(billing).toContain('to="/settings/usage"');
  });

  it("the change-email address stays served — it redirects to the account page", () => {
    // P1 declutter (2026-12-16): the old SecuritySettings page is deleted;
    // email change lives on the redesign account page and the old address
    // redirects there.
    const app = SRC("../../App.jsx");
    expect(app).toContain('<Route path="/settings/email" element={<Navigate to="/settings/security/email" replace />}');
    expect(fs.existsSync(path.resolve(__dirname, "../../pages/settings/SecuritySettings.jsx"))).toBe(false);
  });
});

describe("settings phase 1 — the empty export page is gone (D9)", () => {
  it("no route, panel or link points at data/export any more", () => {
    // The quoted form is the code reference (a PANEL_PAGES entry, a render branch, a route):
    // a prose mention in a comment explaining where a typed address lands is not a link.
    const app = SRC("../../App.jsx");
    expect(app).not.toContain('"data/export"');
  });
});
