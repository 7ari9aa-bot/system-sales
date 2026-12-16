import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fmtMoney } from "@/cashier/lib/format";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("live20-b", () => {
  it("voice SAFE_GUTTER at lg, rail 52, solid header, skeleton ltr shell", () => {
    expect(read("./components/dashboard/DashboardLayout.jsx")).toContain("lg:pr-24");
    expect(read("./pages/facebook/FacebookLayout.jsx")).toContain("_52px]");
    expect(read("./pages/instagram/InstagramLayout.jsx")).toContain("_52px]");
    expect(read("./components/dashboard/Header.jsx")).not.toContain("bg-background/80");
    expect(read("./components/AppShellSkeleton.jsx")).toContain('dir="ltr"');
  });
  it("currency label nested RTL isolate", () => {
    expect(fmtMoney(450)).toBe("\u2066450.00\u00A0\u202Dج.م\u202C\u2069");
  });
});
