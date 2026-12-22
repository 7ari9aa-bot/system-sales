import { describe, expect, it } from "vitest";
import { channelIncluded, firstPlanForChannel, planSellableOnline, PLAN_COLORS, PLAN_PAGES } from "./PlansSettings.jsx";

const plans = [
  { code: "starter", features: { channels: ["whatsapp", "webchat"] } },
  { code: "basic", features: { channels: ["whatsapp", "telegram", "webchat"] } },
  { code: "pro", features: { channels: ["whatsapp", "instagram", "messenger", "facebook", "telegram", "webchat"] } },
  { code: "enterprise", features: { channels: "*" } },
];

describe("plans page helpers", () => {
  it("channel inclusion honours lists and the wildcard", () => {
    expect(channelIncluded(plans[0], "whatsapp")).toBe(true);
    expect(channelIncluded(plans[0], "instagram")).toBe(false);
    expect(channelIncluded(plans[3], "instagram")).toBe(true);
    expect(channelIncluded(null, "whatsapp")).toBe(false);
  });
  it("first unlocking plan is the cheapest that includes the channel", () => {
    expect(firstPlanForChannel(plans, "telegram").code).toBe("basic");
    expect(firstPlanForChannel(plans, "instagram").code).toBe("pro");
    expect(firstPlanForChannel(plans.slice(0,3), "sms")).toBeNull();
  });
  it("every plan has its own colour", () => {
    const colors = Object.values(PLAN_COLORS);
    expect(new Set(colors).size).toBe(colors.length);
    expect(Object.keys(PLAN_COLORS)).toEqual(["starter", "basic", "pro", "business", "enterprise"]);
  });
});

describe("plans function pages", () => {
  it("plan functions live on the merged plan page, compare tab", () => {
    expect(PLAN_PAGES.map((item) => item.to)).toEqual([
      "/settings/plan?tab=compare",
      "/settings/plan?tab=compare",
      "/settings/plan?tab=compare",
    ]);
  });
});

describe("online checkout gating", () => {
  it("only backend-reported sellable plans get a checkout button", () => {
    const sub = { payment: { provider: "polar", sellable_plan_codes: ["basic", "pro"] } };
    expect(planSellableOnline(sub, "basic")).toBe(true);
    expect(planSellableOnline(sub, "enterprise")).toBe(false);
    expect(planSellableOnline({ payment: { sellable_plan_codes: [] } }, "basic")).toBe(false);
    expect(planSellableOnline({}, "basic")).toBe(false);
    expect(planSellableOnline(null, "basic")).toBe(false);
  });
});
