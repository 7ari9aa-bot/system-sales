import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fmtMoney } from "@/cashier/lib/format";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live5-a guards", () => {
  it("currency reads amount then label (LRI isolate)", () => {
    expect(fmtMoney(450)).toBe("\u2066450.00\u00A0\u202Dج.م\u202C\u2069");
  });
  it("greeting name has visible space", () => {
    expect(read("./Header.jsx")).toContain('<bdi className="min-w-0 truncate">');
  });
  it("shift close shows date and explanation not duplicated in filters", () => {
    expect(read("../../cashier/components/shifts/shiftColumns.jsx")).toContain("fmtDate(r.closedAt)");
    expect(read("../../cashier/components/shifts/ShiftFilters.jsx")).not.toContain("الرصيد الدفتري لنهاية اليوم =");
  });
});
