/**
 * وضع الكاشير الداكن: الكاشير بيتبع ثيم النظام المحسوم (resolvedTheme) —
 * CashierApp بيحط `.cashier-dark` على جذر الكاشير لما الثيم داكن، والتوكنز في
 * cashier.css هي اللي تقلب. أصناف Tailwind `dark:` تفضل مقفولة جوه الجزيرة
 * (الـcustom variant في index.css بيستبعد .cashier-root) عشان مفيش نظامين.
 *
 * تاريخيًا الكاشير كان جزيرة فاتحة دايمًا: بلوك `.cashier-dark` موجود ومش
 * متوصل، و95 `bg-white` ونصوص hex صلبة — تفعيل الداكن وقتها كان بيعمل نص
 * فاتح على كارت أبيض 1.09:1. الأسطح والنصوص والحدود المحايدة اتوكنت
 * (bg-card/text-foreground/border-border) والحوارات بقت بواباتها جوه الجذر،
 * فالداكن بقى مفعّل فعلًا. ورق الإيصال/الملصقات يفضل أبيض (سطح طباعة).
 */
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";

const FRONTEND = new URL("../../", import.meta.url);
const read = (rel) => readFileSync(new URL(rel, FRONTEND), "utf8");

const indexCss = read("index.css");
const cashierCss = read("cashier/cashier.css");
const cashierApp = read("cashier/CashierApp.jsx");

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
const darkBlock = cashierCss.slice(
  cashierCss.indexOf(".cashier-root.cashier-dark"),
  cashierCss.indexOf(".cashier-root h1"),
);
const tokenNames = (block) =>
  [...block.matchAll(/--([\w-]+):/g)].map((m) => m[1]);

function cashierSources(dir = "cashier") {
  const out = [];
  for (const entry of readdirSync(new URL(dir, FRONTEND), { withFileTypes: true })) {
    const rel = `${dir}/${entry.name}`;
    if (entry.isDirectory()) out.push(...cashierSources(rel));
    else if (/\.(jsx|js)$/.test(entry.name) && !entry.name.includes(".test."))
      out.push([rel, read(rel)]);
  }
  return out;
}

describe("cashier dark mode is wired to the resolved app theme", () => {
  it("the Tailwind dark variant still excludes the cashier subtree (tokens flip, not dark:)", () => {
    const variant = indexCss.match(/@custom-variant dark \(([^;]+)\);/)?.[1] ?? "";
    expect(variant).toContain(".dark *");
    expect(variant).toContain(".cashier-root");
    expect(variant).toMatch(/not\(:where\(\.cashier-root, \.cashier-root \*\)\)/);
  });

  it("CashierApp adds cashier-dark when resolvedTheme is dark", () => {
    expect(cashierApp).toContain('import { useTheme } from "@/lib/themeContext"');
    expect(cashierApp).toContain("resolvedTheme");
    expect(cashierApp).toMatch(/resolvedTheme === "dark"/);
    expect(cashierApp).toContain('"cashier-dark"');
    // الداكن بـclass صريح مش موروث من .dark
    expect(cashierCss).not.toMatch(/\.dark \.cashier-root/);
    expect(cashierCss).not.toMatch(/\.cashier-root\.dark/);
  });

  it("each mode declares its colour-scheme so native controls match", () => {
    expect(cashierCss).toMatch(/\.cashier-root \{\s*\n?\s*color-scheme: light;/);
    expect(darkBlock).toMatch(/color-scheme: dark;/);
  });

  it("no dead dark: classes remain inside cashier surfaces", () => {
    const offenders = cashierSources()
      .filter(([rel]) => rel.startsWith("cashier/components/") || rel.startsWith("cashier/routes/"))
      .filter(([, src]) => /\bdark:/.test(src))
      .map(([rel]) => rel);
    expect(offenders).toEqual([]);
  });

  it("bg-white survives only on paper/print and white-on-colour translucency", () => {
    const allowed = [
      "cashier/components/pos/ReceiptDialog.jsx", // ورق الإيصال
      "cashier/components/labels/LabelPrintArea.jsx", // ملصق مطبوع
      "cashier/components/labels/labelStyles.js", // إبهام مفتاح على مسار ملوّن
      "cashier/components/products/ProductForm.jsx", // شفافية بيضاء على الأساسي
    ];
    const offenders = cashierSources()
      .filter(([rel, src]) => src.includes("bg-white") && !allowed.includes(rel))
      .map(([rel]) => rel);
    expect(offenders).toEqual([]);
  });

  it("dialog/select/dropdown portals render inside the cashier root", () => {
    for (const rel of [
      "cashier/components/ui/dialog.jsx",
      "cashier/components/ui/alert-dialog.jsx",
      "cashier/components/ui/select.jsx",
      "cashier/components/ui/dropdown-menu.jsx",
    ]) {
      const src = read(rel);
      expect(src, rel).toContain("useCashierPortalContainer");
      expect(src, rel).toContain("container={container}");
    }
    expect(cashierApp).toContain("CashierPortalProvider");
  });
});

describe("cashier token blocks are complete in both modes", () => {
  it("every colour token defined for light is redefined for dark", () => {
    // الخطوط والأنصاف بتتورث من البلوك الفاتح (نفس العنصر) — الألوان لأ.
    const inherited = new Set(["radius", "base-radius"]);
    const light = tokenNames(lightBlock).filter(
      (n) => !n.startsWith("font-") && !inherited.has(n),
    );
    const dark = new Set(tokenNames(darkBlock));
    expect(light.filter((n) => !dark.has(n))).toEqual([]);
  });

  it("the formerly-leaking dashboard tokens are defined in both blocks", () => {
    for (const name of [
      "surface",
      "surface-subtle",
      "primary-soft",
      "accent-soft",
      "warning-soft",
      "success-soft",
      "pill",
      "pill-foreground",
    ]) {
      expect(tokenNames(lightBlock), `light --${name}`).toContain(name);
      expect(tokenNames(darkBlock), `dark --${name}`).toContain(name);
    }
  });
});

describe("the cashier palettes are AA on their own tokens", () => {
  for (const [label, block] of [
    ["light", lightBlock],
    ["dark", darkBlock],
  ]) {
    it(`${label}: primary on primary-foreground reaches 4.5:1`, () => {
      const ratio = contrast(token(block, "primary"), token(block, "primary-foreground"));
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it(`${label}: foreground on card reaches 4.5:1`, () => {
      const ratio = contrast(token(block, "foreground"), token(block, "card"));
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });

    it(`${label}: muted-foreground on card reaches 4.5:1`, () => {
      const ratio = contrast(token(block, "muted-foreground"), token(block, "card"));
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    });
  }
});
