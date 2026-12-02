import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { THEME_TOKENS, SCENE_PALETTE } from "./orb/palette";

/** القاعدة: Material 3 — «Use design tokens instead of hardcoded values»
 *  (m3.material.io/foundations/design-tokens). فممنوع لون hex مكتوب بالإيد في كود
 *  الفويس؛ اللون إما توكن theme.css محوّل، أو خطوة نغمية عليه.
 *  كانت الشاشة بتفتح على تدرّج #0e1b1a → #0b1514 → #081211، والاتنين الأولانيين
 *  مش من theme.css. */
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

const HEX = /#[0-9a-fA-F]{6}\b/g;

describe("voice colours come from theme.css, never invented", () => {
  it("the call screen carries no hand-written hex", () => {
    const src = read("./VoiceScreen.jsx");
    expect(src.match(HEX) ?? []).toEqual([]);
  });

  it("the orb scene modules carry no hand-written hex outside the converter", () => {
    for (const file of ["./orb/voiceOrbScene.js", "./orb/looks.js", "./orb/VoiceOrb.jsx"]) {
      const src = read(file);
      expect(src.match(HEX) ?? [], file).toEqual([]);
    }
  });

  it("the screen gradient is built from the theme tokens themselves", () => {
    const src = read("./VoiceScreen.jsx");
    expect(src).toContain("SCENE_PALETTE.skyTop");
    expect(src).toContain("SCENE_PALETTE.skyBottom");
  });

  it("skyBottom is the real theme background and skyTop is one tonal step above it", () => {
    expect(SCENE_PALETTE.skyBottom).toBe(THEME_TOKENS.background);
    expect(SCENE_PALETTE.skyTop).not.toBe(SCENE_PALETTE.skyBottom);
    // نفس الهوية: فرق الإضاءة بس، مش لون تاني
    const lum = (hex) => {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    expect(lum(SCENE_PALETTE.skyTop)).toBeGreaterThan(lum(SCENE_PALETTE.skyBottom));
  });
});
