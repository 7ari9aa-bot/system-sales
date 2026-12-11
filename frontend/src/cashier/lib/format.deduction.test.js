import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { fmtMoneyDeduction, setShopCurrency } from "./format";

afterEach(() => setShopCurrency(undefined));

// A return that rounds to nothing must not print a minus in front of it: the shifts table showed
// "−0.00 ج.م" in red for a day whose returns were a few piastres (or a rounded exchange line).
describe("an amount taken out of the drawer", () => {
  it("carries the minus sign when there is something to take", () => {
    expect(fmtMoneyDeduction(10)).toBe("\u2066−10.00\u00A0\u202Dج.م\u202C\u2069");
    expect(fmtMoneyDeduction(0.01)).toBe("\u2066−0.01\u00A0\u202Dج.م\u202C\u2069");
    expect(fmtMoneyDeduction(1234.5)).toBe("\u2066−1,234.50\u00A0\u202Dج.م\u202C\u2069");
  });

  it("rounds to nothing without a minus, whatever sign it arrives with", () => {
    for (const v of [0, -0, 0.004, -0.004, -0.0049, "0", "0.001", -1e-9]) {
      expect(fmtMoneyDeduction(v), String(v)).toBe("\u20660.00\u00A0\u202Dج.م\u202C\u2069");
    }
  });

  it("never prints a double minus when the server already sent a negative", () => {
    expect(fmtMoneyDeduction(-10)).toBe("\u2066−10.00\u00A0\u202Dج.م\u202C\u2069");
    expect(fmtMoneyDeduction(-0.01)).toBe("\u2066−0.01\u00A0\u202Dج.م\u202C\u2069");
  });

  it("follows the shop's own currency sign", () => {
    setShopCurrency("SAR");
    expect(fmtMoneyDeduction(5)).toMatch(/^[\u2066\u2067]−5\.00[\s\u00A0]/);
    expect(fmtMoneyDeduction(5)).not.toMatch(/ج\.م/);
  });
});

// The four screens that print a return amount must use the guarded formatter. A bare
// `−${fmtMoney(...)}` in any of them brings "−0.00" back on a real screen.
describe("every return column is wired to the guarded formatter", () => {
  const read = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), "utf8");
  const screens = [
    "components/shifts/shiftColumns.jsx",
    "components/shifts/DayReport.jsx",
    "components/shifts/ShiftDetailsDialog.jsx",
    "components/reports/ZReportSection.jsx",
  ];

  for (const screen of screens) {
    it(`${screen} writes returns through fmtMoneyDeduction`, () => {
      const source = read(screen);
      expect(source).toMatch(/fmtMoneyDeduction/);
      expect(source).not.toMatch(/`−\$\{fmtMoney\(/);
    });
  }
});
