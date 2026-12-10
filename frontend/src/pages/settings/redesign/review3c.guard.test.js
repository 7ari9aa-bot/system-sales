import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("review3-c guards", () => {
  test("plans country follows active tenant, not any tenant", () => {
    const s = read("./PlansSettings.jsx");
    expect(s).toContain("activeTenant(user)?.currency");
    expect(s).not.toContain("tenants?.some");
  });
  test("push notifications never read enabled while unavailable", () => {
    const s = read("./NotificationsSettings.jsx");
    expect(s).toContain('channel.channel === "push" ? false : channel.enabled');
    expect(s).toContain("غير متاحة");
  });
  test("channel dates use Latin numerals", () => {
    expect(read("./ChannelsSettings.jsx")).not.toContain('"ar-EG"');
  });
  test("landing web chat chip is Arabic in Arabic", () => {
    expect(read("../../Fihrist.jsx")).toContain("شات الموقع");
  });
});
