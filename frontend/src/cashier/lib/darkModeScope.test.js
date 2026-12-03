/**
 * الوضع الداكن المكسور: الشاشة كانت بتورّث `.dark` من النظام الرئيسي (ThemeProvider بيحطّه على
 * <html> افتراضيًا حسب نظام التشغيل)، والكاشير مبني على لوحة فاتحة صلبة: 95 `bg-white` وكروت
 * بيضاء مقابل 27 صنف `dark:` ناقصين — فالنص اللي بيفتح (`--foreground` الفاتح) كان بيقع على
 * كارت أبيض بتباين 1.09:1، أي نص مش مقروء خالص لأي مالك نظامه داكن.
 *
 * القرار: الكاشير سطح فاتح واحد (زي ما هو مبني ومقاس في كل الجولات)، والوضع الداكن بقى اختياري
 * بـclass صريح `.cashier-dark` — الكود موجود ومش متمسوح، لكنه مش بيتفعّل من غير طلب.
 *
 * الاختبار ده بيثبت إن الوراثة مقفولة فعلًا من ناحيتين: صنف Tailwind نفسه، وبلوك المتغيرات.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const FRONTEND = new URL("../../", import.meta.url);
const read = (rel) => readFileSync(new URL(rel, FRONTEND), "utf8");

const indexCss = read("index.css");
const cashierCss = read("cashier/cashier.css");

function luminance(hex) {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const f = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
/** hsl(h s% l%) → hex، عشان نقيس توكنز الثيم نفسها مش الـhex المكتوب في المكوّنات. */
function hslToHex(h, s, l) {
  const f = (n) => {
    const k = (n + h / 30) % 12;
    const a = (s / 100) * Math.min(l / 100, 1 - l / 100);
    const v = l / 100 - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return Math.round(v * 255).toString(16).padStart(2, "0");
  };
  return `#${f(0)}${f(8)}${f(4)}`;
}
function token(block, name) {
  const m = block.match(new RegExp(`--${name}:\\s*([\\d.]+)\\s+([\\d.]+)%\\s+([\\d.]+)%`));
  if (!m) throw new Error(`token ${name} not found`);
  return hslToHex(Number(m[1]), Number(m[2]), Number(m[3]));
}
const lightBlock = cashierCss.slice(
  cashierCss.indexOf(".cashier-root {"),
  cashierCss.indexOf(".cashier-root.cashier-dark"),
);

describe("dark mode cannot leak into the cashier", () => {
  it("the Tailwind dark variant excludes the cashier subtree", () => {
    const variant = indexCss.match(/@custom-variant dark \(([^;]+)\);/)?.[1] ?? "";
    expect(variant).toContain(".dark *");
    expect(variant).toContain(".cashier-root");
    expect(variant).toMatch(/not\(:where\(\.cashier-root, \.cashier-root \*\)\)/);
  });

  it("the cashier dark token block is opt-in only, never inherited from .dark", () => {
    expect(cashierCss).toContain(".cashier-root.cashier-dark {");
    expect(cashierCss).not.toMatch(/\.dark \.cashier-root/);
    expect(cashierCss).not.toMatch(/\.cashier-root\.dark/);
  });

  it("the cashier declares a light colour-scheme so native controls stay readable", () => {
    expect(cashierCss).toMatch(/\.cashier-root \{\s*\n?\s*color-scheme: light;/);
  });
});

describe("the cashier light palette is AA on its own tokens", () => {
  it("primary on primary-foreground reaches 4.5:1", () => {
    const ratio = contrast(token(lightBlock, "primary"), token(lightBlock, "primary-foreground"));
    expect(ratio).toBeGreaterThanOrEqual(4.5);
  });

  it("foreground on card reaches 4.5:1", () => {
    const ratio = contrast(token(lightBlock, "foreground"), token(lightBlock, "card"));
    expect(ratio).toBeGreaterThanOrEqual(4.5);
  });

  it("muted-foreground on card reaches 4.5:1", () => {
    const ratio = contrast(token(lightBlock, "muted-foreground"), token(lightBlock, "card"));
    expect(ratio).toBeGreaterThanOrEqual(4.5);
  });
});
