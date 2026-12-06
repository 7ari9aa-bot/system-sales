import { describe, expect, test } from "vitest";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import { formatAccountMenuLine } from "./SettingsLayout";

// The account menu's second line is "role · plan", and the plan half must be
// the server's own plan name — the same string the billing page renders from
// GET /billing/subscription and the pricing page renders from
// GET /public/markets/{country}. It used to be a hardcoded i18n string,
// "المالك · النمو" / "Owner · Growth", for a plan called Growth that the
// catalogue never sold (the catalogue is starter/basic/pro/business/
// enterprise), so the menu contradicted the billing page on every account.
// A local code->name map would drift the same way, so there is deliberately
// no mapping here: the caller passes the name the server returned, verbatim.
const CANONICAL_PLANS = [
  ["starter", "Starter"],
  ["basic", "Basic"],
  ["pro", "Pro"],
  ["business", "Business"],
  ["enterprise", "Enterprise"],
];

describe("formatAccountMenuLine", () => {
  test("every catalogue plan renders under its own server name, never Growth", () => {
    for (const [, name] of CANONICAL_PLANS) {
      const line = formatAccountMenuLine({ roleLabel: "المالك", planName: name });
      expect(line).toContain(name);
      expect(line).not.toMatch(/النمو|Growth/);
    }
  });

  test("the same plan code renders the same name in both languages", () => {
    for (const [, name] of CANONICAL_PLANS) {
      expect(formatAccountMenuLine({ roleLabel: "المالك", planName: name })).toContain(name);
      expect(formatAccountMenuLine({ roleLabel: "Owner", planName: name })).toContain(name);
    }
  });

  test("a plan name passes through verbatim — no local mapping renames it", () => {
    expect(formatAccountMenuLine({ roleLabel: "Owner", planName: "Starter Plus" })).toBe(
      "Owner · Starter Plus",
    );
  });

  test("a missing half leaves the other half standing, never a placeholder plan", () => {
    expect(formatAccountMenuLine({ roleLabel: "المالك", planName: null })).toBe("المالك");
    expect(formatAccountMenuLine({ roleLabel: null, planName: "Starter" })).toBe("Starter");
    expect(formatAccountMenuLine({ roleLabel: null, planName: null })).toBe("");
    expect(formatAccountMenuLine({ roleLabel: "", planName: "" })).toBe("");
  });

  test("no hardcoded plan survives in the locale dictionaries", () => {
    expect(ar["sidebar.role"]).toBeUndefined();
    expect(en["sidebar.role"]).toBeUndefined();
  });
});
