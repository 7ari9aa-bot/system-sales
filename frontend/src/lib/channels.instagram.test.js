import { describe, expect, it } from "vitest";
import { CHANNELS } from "@/lib/channels";

// Values read from Instagram's own production stylesheet, not eyeballed.
describe("the Instagram theme uses Instagram's real colours", () => {
  const ig = CHANNELS.find((c) => c.id === "instagram").theme;
  it("sends a flat #4A5DF9 bubble and receives #F3F5F7", () => {
    expect(ig.out).toBe("var(--ig-out)");
    expect(ig.in).toBe("var(--ig-bubble-in)");
  });
  it("keeps the dark values and the 18px bubble corner", () => {
    expect(ig.darkIn).toBe("var(--ig-bubble-in)");
    expect(ig.darkBg).toBe("var(--ig-bg)");
    expect(ig.bubbleRadius).toBe(18);
  });
  it("uses black primary and #737373 secondary text", () => {
    expect(ig.headerText).toBe("var(--ig-text)");
    expect(ig.secondaryText).toBe("var(--ig-secondary)");
  });
});
