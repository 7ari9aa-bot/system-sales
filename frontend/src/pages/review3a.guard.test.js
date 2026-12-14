import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { hourLabel } from "./Analytics.jsx";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("review3-a guards", () => {
  it("busy hours carry AM/PM (ص/م), not bare 24h", () => {
    expect(hourLabel(10, "ar")).toBe("10ص");
    expect(hourLabel(21, "ar")).toBe("9م");
    expect(hourLabel(0, "en")).toBe("12am");
    expect(hourLabel(12, "en")).toBe("12pm");
  });
  it("size/colour mover hides zero-movement chips", () => {
    const src = read("./Analytics.jsx");
    expect(src).toContain("sizes.filter((s) => (s.units_sold || 0) > 0)");
    expect(src).toContain("colours.filter((c) => (c.units_sold || 0) > 0)");
  });
  it("dashboard title is visible, not sr-only, and goes through i18n", () => {
    const src = read("../apparel/dashboard/ApparelDashboard.jsx");
    expect(src).not.toContain('className="sr-only">لوحة تحكم');
    // No hard-coded Arabic title in the English UI (design elevation
    // phase 1): title + period resolve from the dictionaries.
    expect(src).toContain('t("home.apparelDashboard.title")');
    expect(src).toContain('t("home.apparelDashboard.period")');
    expect(src).not.toContain("لوحة تحكم متجر الملابس");
    expect(read("../lib/i18n/ar.js")).toContain('"home.apparelDashboard.period": "آخر 30 يوماً"');
    expect(read("../lib/i18n/en.js")).toContain('"home.apparelDashboard.title": "Apparel store dashboard"');
  });
});
