import { describe, expect, test } from "vitest";
import { channelLocked, channelPlanGate, PLAN_COLORS } from "./planGate";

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
    expect(gate.billingUrl).toBe("/settings/advanced/billing?plan=pro&channel=facebook");
    const basic = channelPlanGate(starter, "telegram", "ar");
    expect(basic.label).toBe("الأساسية");
    expect(basic.color).not.toEqual(gate.color);
  });

  test("every plan has a distinct colour", () => {
    const fgs = Object.values(PLAN_COLORS).map((c) => c.fg);
    expect(new Set(fgs).size).toBe(fgs.length);
  });
});
