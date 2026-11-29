import { describe, expect, it } from "vitest";
import { gateFor } from "@/lib/appGate";

describe("gateFor", () => {
  it("says nothing while the shell is unknown or allows the application", () => {
    expect(gateFor(null, "ar")).toBeNull();
    expect(gateFor(undefined, "ar")).toBeNull();
    expect(gateFor({ allowed: true, reason: "allowed" }, "ar")).toBeNull();
    expect(gateFor({ reason: "not_entitled" }, "ar")).toBeNull();
  });

  it("names the plan when the application is not entitled", () => {
    const gate = gateFor(
      { allowed: false, reason: "not_entitled", application: "apparel.purchasing" },
      "ar",
    );
    expect(gate.title).toContain("خطتك");
    expect(gate.cta).toEqual({ label: "الاشتراك والخطة", to: "/settings/billing" });
    expect(gate.family).toBe("not_entitled");
  });

  it("sends a sector this release does not ship to the applications page", () => {
    const gate = gateFor(
      { allowed: false, reason: "unknown_application:pharmacies", application: "pharmacies" },
      "ar",
    );
    expect(gate.family).toBe("unknown_application");
    expect(gate.cta.to).toBe("/apps");
  });

  it("explains an installation that is still running and offers no button", () => {
    const gate = gateFor({ allowed: false, reason: "installation_pending" }, "ar");
    expect(gate.family).toBe("installation");
    expect(gate.cta).toBeNull();
  });

  it("treats a dependency refusal as one family", () => {
    expect(gateFor({ allowed: false, reason: "dependency_not_entitled:apparel" }, "ar").family).toBe(
      "dependency",
    );
    expect(gateFor({ allowed: false, reason: "dependency_inactive:apparel" }, "ar").family).toBe(
      "dependency",
    );
  });

  it("never leaves a refusal without a sentence, even for a reason it does not know", () => {
    const gate = gateFor({ allowed: false, reason: "something_new" }, "ar");
    expect(gate.family).toBe("unavailable");
    expect(gate.title.length).toBeGreaterThan(0);
    expect(gate.body.length).toBeGreaterThan(0);
  });

  it("answers in English when the interface is English", () => {
    const gate = gateFor({ allowed: false, reason: "not_installed" }, "en");
    expect(gate.title).toContain("not installed");
    expect(gate.cta.to).toBe("/settings/workspace");
  });

  it("keeps the application title so the owner knows which one is refused", () => {
    const gate = gateFor(
      { allowed: false, reason: "not_entitled", title_ar: "المشتريات والموردون" },
      "ar",
    );
    expect(gate.application).toBe("المشتريات والموردون");
  });
});
