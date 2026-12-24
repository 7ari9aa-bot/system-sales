import { describe, expect, it } from "vitest";
import { qualityDot } from "./WhatsAppPlatform";

describe("WhatsAppPlatform quality dot", () => {
  it("uses WhatsApp quality colours", () => {
    expect(qualityDot("GREEN")).toBe("#00a884");
    expect(qualityDot("RED")).toBe("#ea0038");
    expect(qualityDot(null)).toBe("#8696a0");
  });
});
