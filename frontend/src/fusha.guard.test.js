/**
 * Fusha guard (dashboard audit 2026-12-16, P2): product UI copy is formal
 * Arabic only. This guards the blocks converted in P2 — analytics and
 * assistant keys in lib/i18n/ar.js, plus the embedded copy of brand
 * marketing, products/inventory, and the website page — so dialect does
 * not creep back in. Conversation content (what the assistant says in a
 * chat, in the merchant's chosen dialect) is not UI copy and is not
 * scanned; neither are code comments.
 *
 * BatchProductIntake.jsx was deleted in P1 (dead, no importer); P4 keeps a
 * single product-entry path, so no exclusion remains here.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const srcRoot = path.dirname(fileURLToPath(import.meta.url));

// Unambiguous Egyptian-dialect words (and dialect loanwords with a clear
// formal equivalent: بوست/شات/كارت/فلتر/ماركة). Words that are also
// formal Arabic (يبقى، فيه، عليها، تحت…) are deliberately absent.
const DIALECT = [
  "عشان", "علشان", "كده", "كدة", "دلوقتي", "إزاي", "ازاي", "عايز", "عاوز",
  "لسه", "لسة", "برضه", "أوي", "شوية", "مفيش", "بتاع", "بتاعة", "يلا",
  "خليك", "بقى", "شوف", "ابعت", "استنى", "خلاص", "حاجة", "حاجات", "دوس",
  "النهارده", "امبارح", "كمان", "بس", "مش", "اللي", "ده", "دي", "دول",
  "إيه", "ايه", "كام", "فين", "إمتى", "ليه", "بوست", "بوستات", "شات",
  "كارت", "كروت", "ضيف", "اختار", "مربوط", "متجدول", "شغال", "شغالة",
  "مقفول", "مقفولة", "أيوه", "إنت", "فلتر", "فلاتر", "ماركة", "ماركات",
  "مستني", "مستنية", "تاني", "تانية", "أكتر", "سيبها", "سيبه", "هيبقى",
  "هتلاقي", "اتنشر", "اتسجل", "اتلغى", "بنحمّل", "جرّب تاني",
];
const AR = "\\u0600-\\u06FF";
const wordRe = new RegExp(
  `(?<![${AR}])(${DIALECT.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?![${AR}])`,
  "g",
);
// Dialect negation: ما + verb ending in ش (ما ينفعش، ما اتبعتش…).
const negationRe = new RegExp(`(?<![${AR}])ما\\s+[${AR}]+ش(?![${AR}])`, "g");

function dialectHits(text) {
  return [...text.matchAll(wordRe), ...text.matchAll(negationRe)].map((m) => m[0]);
}

function stripComments(code) {
  return code
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/(?<!:)\/\/.*$/gm, " ");
}

function walk(rel) {
  const abs = path.join(srcRoot, rel);
  if (statSync(abs).isFile()) return [rel];
  return readdirSync(abs, { withFileTypes: true }).flatMap((entry) => {
    const child = path.join(rel, entry.name);
    if (entry.isDirectory()) return walk(child);
    return /\.(js|jsx)$/.test(entry.name) && !entry.name.includes(".test.")
      ? [child]
      : [];
  });
}

describe("formal Arabic UI copy (P2 fusha guard)", () => {
  it("analytics/assistant/catalog/inventory keys in ar.js carry no dialect", () => {
    const ar = readFileSync(path.join(srcRoot, "lib/i18n/ar.js"), "utf8");
    const prefixes = [
      "analytics.", "salesAssistant.", "planApproval.", "draftReview.",
      "memory.", "kpi.", "notice.", "catalog.", "inv.",
    ];
    const offenders = [];
    for (const line of ar.split("\n")) {
      const match = line.match(/^\s*"([^"]+)":\s*"(.*)",?\s*$/);
      if (!match || !prefixes.some((p) => match[1].startsWith(p))) continue;
      const hits = dialectHits(match[2]);
      if (hits.length) offenders.push(`${match[1]}: ${hits.join("، ")}`);
    }
    expect(offenders).toEqual([]);
  });

  it("embedded brand-marketing, products/inventory and website copy carries no dialect", () => {
    const files = [
      ...walk("pages/brandMarketing"),
      ...walk("cashier/components/products"),
      ...walk("cashier/components/inventory"),
      ...walk("components/analytics"),
      "cashier/routes/_authed/inventory.index.jsx",
      "pages/Websites.jsx",
      "pages/DraftCarts.jsx",
      "pages/DraftCheckout.jsx",
      "pages/Analytics.jsx",
      "pages/AnalyticsDetail.jsx",
      "pages/analyticsShared.jsx",
    ];
    const offenders = [];
    for (const rel of files) {
      const code = stripComments(readFileSync(path.join(srcRoot, rel), "utf8"));
      code.split("\n").forEach((line, index) => {
        const hits = dialectHits(line);
        if (hits.length) offenders.push(`${rel}:${index + 1}: ${hits.join("، ")}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});
