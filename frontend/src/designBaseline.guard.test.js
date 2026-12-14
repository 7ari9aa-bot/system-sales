import { describe, expect, it } from "vitest";
import {
  contrastRatio,
  countLiterals,
  countSmallTargets,
  countSmallText,
  hslToRgb,
  parseTokenScopes,
} from "../scripts/design-baseline.mjs";

// The design baseline is reporting-only, but its numbers steer the whole
// elevation plan, so the counting itself is pinned: a scanner that quietly
// under-counts would fake progress in every later phase.
describe("design baseline measurement", () => {
  it("counts literal colours but not token references", () => {
    const text = [
      "color: #fff; background: #0b6e5d; border-color: rgb(1,2,3);",
      "outline: hsl(120 50% 50%); fill: hsl(var(--primary));",
      'className="bg-red-500 text-slate-700 bg-primary"',
      "color: var(--st-text, #202223);",
    ].join("\n");
    const counts = countLiterals(text);
    expect(counts.hex).toBe(3);
    expect(counts.fallbackHex).toBe(1);
    expect(counts.rgb).toBe(1);
    expect(counts.hsl).toBe(1);
    expect(counts.paletteClass).toBe(2);
    expect(counts.total).toBe(7);
  });

  it("counts height classes under the touch floors, not widths", () => {
    const counts = countSmallTargets('className="h-8 h-10 h-11 min-h-9 size-6 w-4 h-[38px]"');
    expect(counts.under44).toBe(5);
    expect(counts.under40).toBe(4);
  });

  it("counts functional text under 12px", () => {
    const counts = countSmallText('className="text-[11px] text-[12px] text-[10.5px]" font-size: 11px;');
    expect(counts.under12).toBe(3);
    expect(counts.at11).toBe(2);
  });

  it("computes WCAG contrast from HSL channel tokens", () => {
    const black = hslToRgb(0, 0, 0);
    const white = hslToRgb(0, 0, 100);
    expect(contrastRatio(black, white)).toBeCloseTo(21, 5);
    const scopes = parseTokenScopes(
      ":root { --background: 0 0% 100%; --foreground: 0 0% 0%; --wa-text: #111b21; } .x { color: red; }",
    );
    expect(scopes).toHaveLength(1);
    expect(scopes[0].selector).toBe(":root");
    expect(contrastRatio(scopes[0].tokens.foreground, scopes[0].tokens.background)).toBeCloseTo(21, 5);
  });
});
