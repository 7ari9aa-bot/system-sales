import { describe, expect, it } from "vitest";
import { fillDailyTrend, refundRatePct } from "./useSalesStats";

describe("fillDailyTrend", () => {
  it("fills omitted zero-sale days so axis spacing is true time (live17)", () => {
    const out = fillDailyTrend([
      { label: "2026-12-08", revenue: 450, orders: 2 },
      { label: "2026-12-11", revenue: 110, orders: 1 },
    ]);
    expect(out.map((r) => r.label)).toEqual(["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]);
    expect(out[1]).toEqual({ label: "2026-12-09", revenue: 0, orders: 0 });
    expect(out[0].revenue).toBe(450);
  });
  it("leaves empty/single series alone", () => {
    expect(fillDailyTrend([])).toEqual([]);
    expect(fillDailyTrend([{ label: "2026-12-08", revenue: 1 }])).toHaveLength(1);
  });
});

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
