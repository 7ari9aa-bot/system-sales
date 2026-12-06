import { describe, expect, it } from "vitest";
import { refundRatePct } from "./useSalesStats";

describe("refundRatePct", () => {
  it("is refunded over gross for the same window, to one decimal", () => {
    // The demo window that exposed the bug: 4,742.38 refunded of 19,509.78 gross is ~24.3%,
    // not the hard-coded 2.1% the Analytics page used to print.
    expect(refundRatePct(19509.78, 4742.38)).toBe(24.3);
    expect(refundRatePct(1000, 0)).toBe(0);
    expect(refundRatePct(1000, 1000)).toBe(100);
  });

  it("is null when nothing was sold — never a reassuring-looking zero", () => {
    expect(refundRatePct(0, 0)).toBeNull();
    expect(refundRatePct(0, 50)).toBeNull();
    expect(refundRatePct(null, 50)).toBeNull();
  });
});
