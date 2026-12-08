import { describe, expect, it, vi } from "vitest";
vi.setConfig({ testTimeout: 20000 });
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import ar from "./ar";
import en from "./en";

// Prevention (Review Team 3): a t("key", "English fallback") whose key is in
// neither dictionary silently shows English to Arabic users, and a bare
// t("key") shows the raw key itself. Every literal dotted key used through
// the app i18n (lib/i18n) must exist in BOTH dictionaries.
const SRC = new URL("../..", import.meta.url).pathname;

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

describe("every literal t() key exists in both dictionaries", () => {
  it("scans app-i18n consumers for missing keys", () => {
    const missing = [];
    for (const file of walk(SRC)) {
      if (!/\.(js|jsx)$/.test(file) || /\.test\./.test(file)) continue;
      const src = readFileSync(file, "utf8");
      // Only files whose t comes from the app dictionary. Marketing pages use
      // lib/marketing-i18n (its own dict); cashier/voice copy is inline.
      if (!/from\s+["'][^"']*lib\/i18n["']|from\s+["']@\/lib\/i18n["']/.test(src)) continue;
      if (/marketing-i18n/.test(src) && !/useT|useOptionalT/.test(src)) continue;
      for (const m of src.matchAll(/\bt\(\s*["']([a-zA-Z][\w]*(?:\.[\w]+)+)["']/g)) {
        const key = m[1];
        if (!(key in ar) || !(key in en)) missing.push(`${file.replace(SRC, "")}: ${key}`);
      }
    }
    expect(missing).toEqual([]);
  });
});
