import { describe, expect, it } from "vitest";
import { fillDailyTrend } from "./useSalesStats";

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

// The dashboard delta and the return rate are no longer computed in the
// browser: the comparison percentage comes from the period_over_period
// owner inside the overview payload (minimum-n gate included), and the
// return rate is the return_rate metric. A second browser formula is
// how the dashboard and the analytics card disagreed for one window.
describe("single number owner", () => {
  it("exports no browser-side percentage helpers", async () => {
    const mod = await import("./useSalesStats");
    expect(mod.refundRatePct).toBeUndefined();
    expect(mod.percentDelta).toBeUndefined();
  });
});
