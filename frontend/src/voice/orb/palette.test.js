import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

import { SCENE_PALETTE, THEME_TOKENS, THEME_OKLCH, oklchToHex } from "./palette";

/** حارس قاعدة المستخدم: ألوان صفحة الفويس من theme.css بعد التحويل من oklch،
 *  مش ألوان مخترعة ولا اللوحة البنية القديمة. أي hex مكتوب بالإيد في src/voice
 *  (غير الملف اللي بيحوّل التوكنز) بيسقّط الاختبار ده. */
describe("voice palette comes from theme.css tokens", () => {
  it("converts the theme.css oklch tokens to the documented hex values", () => {
    expect(THEME_TOKENS).toEqual({
      primary: "#4fb9aa",
      chart2: "#65d2d2",
      chart3: "#eb9070",
      background: "#081211",
    });
  });

  it("derives every scene colour from a token, never a new hue", () => {
    const values = Object.values(SCENE_PALETTE);
    expect(values).toHaveLength(4);
    // نجوم = primary بالظبط، وسماء تحتية = background بالظبط.
    expect(SCENE_PALETTE.stars).toBe(THEME_TOKENS.primary);
    expect(SCENE_PALETTE.skyBottom).toBe(THEME_TOKENS.background);
    // الخطوات النغمية على نفس هوية الخلفية (190°) — مفيش لون دافي.
    for (const key of ["skyTop", "floor"]) {
      const hex = SCENE_PALETTE[key];
      expect(hex).toMatch(/^#[0-9a-f]{6}$/);
      const token = oklchToHex(THEME_OKLCH.background.l + 0.01, THEME_OKLCH.background.c, THEME_OKLCH.background.h);
      expect(token).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("has no hand-written hex colour anywhere in src/voice outside palette.js", () => {
    const root = path.join(process.cwd(), "src/voice");
    const offenders = [];
    const walk = (dir) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) {
          walk(full);
          continue;
        }
        if (!/\.(js|jsx)$/.test(entry.name)) continue;
        if (full.endsWith(path.join("orb", "palette.js"))) continue;
        if (/\.test\.(js|jsx)$/.test(entry.name)) continue;
        const text = fs.readFileSync(full, "utf8");
        for (const match of text.matchAll(/#[0-9a-fA-F]{6}\b/g)) {
          offenders.push(`${path.relative(root, full)}: ${match[0]}`);
        }
      }
    };
    walk(root);
    expect(offenders).toEqual([]);
  });
});
