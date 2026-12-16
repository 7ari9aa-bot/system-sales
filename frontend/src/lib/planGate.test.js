import { describe, expect, test } from "vitest";
import {
  applicationPlanGate,
  BRAND_MARKETING_APPLICATION,
  channelLocked,
  channelPlanGate,
  PLAN_COLORS,
} from "./planGate";

const starter = {
  plan: { code: "starter", features: { channels: ["whatsapp", "webchat"] } },
  channel_plans: {
    whatsapp: { code: "starter", name: "Starter" },
    telegram: { code: "basic", name: "Basic" },
    facebook: { code: "pro", name: "Pro" },
    messenger: { code: "pro", name: "Pro" },
  },
};

describe("planGate", () => {
  test("included channels are not locked, excluded ones are", () => {
    expect(channelLocked(starter, "whatsapp")).toBe(false);
    expect(channelLocked(starter, "facebook")).toBe(true);
    expect(channelLocked(starter, "telegram")).toBe(true);
  });

  test("unknown subscription data never locks (backend still gates)", () => {
    expect(channelLocked(null, "facebook")).toBe(false);
    expect(channelLocked({ plan: { code: "pro" } }, "facebook")).toBe(false);
    expect(channelLocked({ plan: { features: { channels: "*" } } }, "facebook")).toBe(false);
  });

  test("gate carries required plan name, its colour and billing redirect", () => {
    const gate = channelPlanGate(starter, "facebook", "ar");
    expect(gate.locked).toBe(true);
    expect(gate.label).toBe("الاحترافية");
    expect(gate.color).toEqual(PLAN_COLORS.pro);
    expect(gate.billingUrl).toBe("/settings/plan?tab=compare&plan=pro&channel=facebook");
    const basic = channelPlanGate(starter, "telegram", "ar");
    expect(basic.label).toBe("الأساسية");
    expect(basic.color).not.toEqual(gate.color);
  });

  test("every plan has a distinct colour", () => {
    const fgs = Object.values(PLAN_COLORS).map((c) => c.fg);
    expect(new Set(fgs).size).toBe(fgs.length);
  });
});

describe("applicationPlanGate (Brand Marketing)", () => {
  const applicationPlans = {
    [BRAND_MARKETING_APPLICATION]: { code: "business", name: "Business" },
  };
  const sub = (code, entitled) => ({
    plan: { code },
    entitled_applications: entitled,
    application_plans: applicationPlans,
  });

  test.each(["starter", "basic", "pro"])(
    "%s is locked with the business plan name, colour and plans page",
    (code) => {
      const gate = applicationPlanGate(
        sub(code, ["retail.core"]),
        BRAND_MARKETING_APPLICATION,
        "ar",
      );
      expect(gate.known).toBe(true);
      expect(gate.locked).toBe(true);
      expect(gate.requiredPlan.code).toBe("business");
      expect(gate.label).toBe("الأعمال");
      expect(gate.color).toEqual(PLAN_COLORS.business);
      expect(gate.billingUrl).toBe("/settings/plan?tab=compare&plan=business");
    },
  );

  test.each(["business", "enterprise"])("%s opens normally", (code) => {
    const gate = applicationPlanGate(
      sub(code, ["retail.core", BRAND_MARKETING_APPLICATION]),
      BRAND_MARKETING_APPLICATION,
      "ar",
    );
    expect(gate.locked).toBe(false);
  });

  test("a bought add-on opens it below business; no subscription locks", () => {
    expect(
      applicationPlanGate(
        sub("pro", [BRAND_MARKETING_APPLICATION]),
        BRAND_MARKETING_APPLICATION,
      ).locked,
    ).toBe(false);
    expect(
      applicationPlanGate(
        { status: "none", entitled_applications: [], application_plans: applicationPlans },
        BRAND_MARKETING_APPLICATION,
      ).locked,
    ).toBe(true);
  });

  test("unknown entitlement data never locks in the UI", () => {
    for (const subscription of [null, undefined, {}, { plan: { code: "starter" } }]) {
      const gate = applicationPlanGate(subscription, BRAND_MARKETING_APPLICATION);
      expect(gate.known).toBe(false);
      expect(gate.locked).toBe(false);
    }
  });
});
