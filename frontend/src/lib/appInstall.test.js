import { describe, expect, it } from "vitest";
import { entitledApplications, installCopy, installState } from "./appInstall";

describe("installing the application on a store", () => {
  it("reads the shell's verdict as one of three states", () => {
    expect(installState(null)).toBe("unknown");
    expect(installState({})).toBe("unknown");
    expect(installState({ allowed: true, reason: "ok" })).toBe("installed");
    expect(installState({ allowed: false, reason: "not_installed" })).toBe("needs_install");
  });

  it("never offers an install button for a refusal installing cannot fix", () => {
    // A button that cannot work is worse than no button: it reads as the product's fault.
    for (const reason of [
      "not_entitled",
      "no_workspace_access",
      "workspace_inactive",
      "tenant_not_operational",
      "industry_not_supported:pharmacy",
      "installation_failed",
      "capability_missing",
    ]) {
      expect(installState({ allowed: false, reason })).toBe("blocked");
    }
  });

  it("counts an application the plan covers as installable even before it is installed", () => {
    const covered = entitledApplications({
      applications: [
        { key: "apparel", title_ar: "الملابس", allowed: false, reason: "not_installed" },
        { key: "apparel.purchasing", title_ar: "المشتريات", allowed: true, reason: "ok" },
        { key: "restaurants", title_ar: "المطاعم", allowed: false, reason: "not_entitled" },
      ],
    });
    expect(covered.map((row) => row.key)).toEqual(["apparel", "apparel.purchasing"]);
  });

  it("says nothing is covered rather than inventing an application", () => {
    expect(entitledApplications({})).toEqual([]);
    expect(entitledApplications(null)).toEqual([]);
    expect(entitledApplications({ applications: [{ key: "apparel", allowed: false, reason: "not_entitled" }] })).toEqual([]);
  });

  it("explains the install in Arabic and English, with no server vocabulary", () => {
    for (const lang of ["ar", "en"]) {
      const copy = installCopy(lang);
      expect(copy.button.trim().length).toBeGreaterThan(0);
      expect(copy.steps.length).toBeGreaterThanOrEqual(3);
      expect(copy.features.length).toBeGreaterThan(0);
      // The owner must never be handed an internal reason code to decode.
      const text = JSON.stringify(copy);
      for (const code of ["not_installed", "not_entitled", "workspace_id", "application_key", "installation"]) {
        expect(text.includes(code)).toBe(false);
      }
    }
  });

  it("falls back to Arabic for an unknown language", () => {
    expect(installCopy("fr")).toEqual(installCopy("ar"));
  });
});
