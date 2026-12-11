import { describe, expect, test, vi } from "vitest";
import { fetchPlanPrices, formatMonthlyPrice, planPriceLine } from "./planPrices";

describe("planPrices — the price before the commitment", () => {
  test("reads monthly prices from the public catalogue for the country", async () => {
    const apiFn = vi.fn(async () => ({
      currency: "EGP",
      plans: [
        { code: "starter", prices: [{ interval: "month", price: 0 }] },
        { code: "pro", prices: [{ interval: "year", price: 4990 }, { interval: "month", price: 499 }] },
        { code: "enterprise", custom_price: true, prices: [] },
      ],
    }));
    const prices = await fetchPlanPrices("EG", apiFn);
    expect(apiFn).toHaveBeenCalledWith("/public/markets/EG", { method: "GET" });
    expect(planPriceLine(prices, "starter", "ar")).toBe("مجاناً");
    expect(planPriceLine(prices, "pro", "ar")).toBe("\u2066499\u00A0\u2067ج.م\u2069\u2069 / شهرياً");
    expect(planPriceLine(prices, "enterprise", "ar")).toContain("سعر مخصص");
    expect(planPriceLine(prices, "basic", "ar")).toBeNull();
  });

  test("unreachable catalogue returns null — never an invented price", async () => {
    expect(await fetchPlanPrices("SA", async () => { throw new Error("down"); })).toBeNull();
    expect(await fetchPlanPrices("", async () => ({}))).toBeNull();
    expect(formatMonthlyPrice(null, "SAR", "ar")).toBeNull();
    expect(formatMonthlyPrice(199, "SAR", "ar")).toBe("\u2066199\u00A0\u2067ر.س\u2069\u2069 / شهرياً");
    expect(formatMonthlyPrice(499, "EGP", "en")).toBe("\u2066499\u00A0\u2067EGP\u2069\u2069 / month");
  });
});
