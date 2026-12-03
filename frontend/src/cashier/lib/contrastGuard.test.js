/**
 * أبيض على البرتقالي كان 2.98:1 — تحت AA بكتير (المطلوب 4.5:1 للنص العادي).
 *
 * الفحص القديم كان بيدوّر على لون واحد بعينه، فاللون بيفضل يرجع: أي زر جديد بيتكتب بـhex
 * حر في الـclassName، ومحدش بيقيسه. الحارس ده بيقرا **كل** زوج «خلفية hex + نص أبيض» في
 * شاشات الكاشير ويحسب التباين فعليًا، فأي لون فاتح جديد بيسقط الاختبار بدل ما يتبعت للمالك.
 *
 * المقاييس: WCAG 2.2 SC 1.4.3 — 4.5:1 للنص العادي، و3:1 لحدود العناصر (SC 1.4.11) مش هنا.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const CASHIER = new URL("../", import.meta.url);

function walk(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) out.push(...walk(full));
    else if (/\.(jsx|js)$/.test(name) && !/\.test\./.test(name)) out.push(full);
  }
  return out;
}

function luminance(hex) {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const f = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/**
 * كل زوج خلفية-صلبة + نص أبيض **على نفس العنصر**.
 *
 * بنقسّم الـclassName لتوكنز: التوكن اللي بادئ بـ`[&_...]` بيخصّ عنصر جوّه الجدول مش العنصر
 * نفسه، فبنستبعده (وإلا اتقرا نص أبيض على كارت فاتح وهو مش كده). والباقي بيتقارن بنفس الحالة:
 * `hover:bg` مع `hover:text-white`، والـbg بلا حالة مع نص بلا حالة.
 */
function whiteOnColourPairs() {
  const pairs = [];
  for (const file of walk(CASHIER.pathname)) {
    const src = readFileSync(file, "utf8");
    for (const chunk of src.split(/["'`]/)) {
      if (!chunk.includes("text-white")) continue;
      const tokens = chunk.split(/\s+/).filter(Boolean);
      const state = (token) => (token.includes(":") ? token.slice(0, token.lastIndexOf(":")) : "");
      const whites = tokens
        .filter((t) => /(^|:)!?text-white$/.test(t) && !state(t).startsWith("["))
        .map((t) => state(t));
      if (whites.length === 0) continue;
      for (const token of tokens) {
        const bg = token.match(/(^|:)!?bg-\[#([0-9A-Fa-f]{6})\]$/);
        if (!bg) continue;
        const bgState = state(token);
        if (bgState.startsWith("[")) continue;
        const paired = whites.some((w) => w === bgState || w === "" || bgState === "");
        if (paired) pairs.push({ file: file.replace(CASHIER.pathname, ""), bg: `#${bg[2]}` });
      }
    }
  }
  return pairs;
}

describe("white text on a solid colour meets WCAG AA", () => {
  it("finds the pairs at all, so a green run is not an empty run", () => {
    expect(whiteOnColourPairs().length).toBeGreaterThan(20);
  });

  it("every white-on-colour pair in the cashier reaches 4.5:1", () => {
    const bad = whiteOnColourPairs()
      .map((p) => ({ ...p, ratio: contrast(p.bg, "#FFFFFF") }))
      .filter((p) => p.ratio < 4.5);
    expect(bad.map((p) => `${p.file} ${p.bg} ${p.ratio.toFixed(2)}:1`)).toEqual([]);
  });

  it("the primary ledger button is the AA shade, not the old 2.98:1 one", () => {
    const styles = readFileSync(new URL("./../components/ui-kit/ledgerStyles.js", import.meta.url), "utf8");
    const primary = styles.match(/BTN_PRIMARY =\s*\n?\s*"([^"]+)"/)?.[1] ?? "";
    const bg = primary.match(/!bg-\[#([0-9A-Fa-f]{6})\]/)?.[1];
    expect(bg).toBeTruthy();
    expect(contrast(`#${bg}`, "#FFFFFF")).toBeGreaterThanOrEqual(4.5);
    expect(styles).not.toContain("E8761A");
  });
});
