import { describe, expect, it } from "vitest";
import { centsMoney, centsToMoneyExact, moneyCents, moneyCentsExact } from "./money";

// MNT-03: one parser, two named return types. The orders copy used to read
// a sub-cent amount as 0 while the homepage rounded it — pin the unified
// behaviour so the two surfaces can never disagree about owed cash again.
describe("money parsing (single source)", () => {
  it("parses plain decimals identically as Number and BigInt", () => {
    for (const [input, cents] of [["40.00", 4000], ["0.1", 10], ["1250.75", 125075], ["-3.50", -350], ["0", 0]]) {
      expect(moneyCents(input)).toBe(cents);
      expect(moneyCentsExact(input)).toBe(BigInt(cents));
    }
  });

  it("rounds sub-cent amounts half away from zero instead of reading them as 0", () => {
    expect(moneyCents("10.005")).toBe(1001);
    expect(moneyCentsExact("10.005")).toBe(1001n);
    expect(moneyCents("0.850784")).toBe(85);
    expect(moneyCents("-0.855")).toBe(-86);
    expect(moneyCents("-0.004")).toBe(0);
  });

  it("reads invalid input as 0, never NaN", () => {
    for (const input of ["", "abc", null, undefined, NaN, Infinity]) {
      expect(moneyCents(input)).toBe(0);
      expect(moneyCentsExact(input)).toBe(0n);
    }
  });

  it("keeps exactness beyond float64 in the BigInt form", () => {
    expect(moneyCentsExact("99999999999999.99")).toBe(9999999999999999n);
    expect(centsToMoneyExact(9999999999999999n)).toBe("99999999999999.99");
    expect(centsToMoneyExact(-350n)).toBe("-3.50");
  });

  it("formats Number cents back to the API Decimal string", () => {
    expect(centsMoney(4000)).toBe("40.00");
    expect(centsMoney(-350)).toBe("-3.50");
    expect(centsMoney(5)).toBe("0.05");
  });
});
