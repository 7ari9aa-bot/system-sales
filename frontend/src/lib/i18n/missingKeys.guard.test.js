import { describe, expect, it } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ar from "./ar";
import en from "./en";

// Review team 2: t("common.retry", "Retry") and friends were never added to
// either dictionary, so the Arabic UI showed the English fallback ("Retry"
// on ~25 error states) and t("ls.close") rendered its own key as an
// aria-label. Every literal dotted key used in src must exist in both.
const srcRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = path.join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.(js|jsx)$/.test(name) && !name.includes(".test.")) out.push(p);
  }
  return out;
}
describe("i18n literal keys exist in both dictionaries", () => {
  it("no t('a.b') call resolves to its fallback or its own key", () => {
    const missing = [];
    for (const file of walk(srcRoot)) {
      const text = readFileSync(file, "utf8");
      for (const m of text.matchAll(/\bt\(\s*["']([a-zA-Z][\w-]*(?:\.[\w-]+)+)["']/g)) {
        if (!(m[1] in ar) || !(m[1] in en)) missing.push(`${m[1]} (${path.relative(srcRoot, file)})`);
      }
    }
    expect([...new Set(missing)].sort()).toEqual([]);
  });
  it("ar and en carry the same key set", () => {
    expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
  });
});
