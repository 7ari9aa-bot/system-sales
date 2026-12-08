/**
 * Every static t("key") in a file that uses the app dictionary must exist in
 * BOTH dictionaries. A missing key renders the English fallback (or the raw
 * key) to Arabic users — e.g. common.retry showed "Retry" on every Arabic
 * error banner, and analytics.noData showed the literal key.
 * Failing-first (review team 1, 2026-12-08).
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import ar from "./ar";
import en from "./en";

const srcRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.(js|jsx)$/.test(name) && !name.includes(".test.")) out.push(full);
  }
  return out;
}

describe("i18n dictionary completeness", () => {
  it("ar and en carry exactly the same keys", () => {
    expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
  });

  it("every static t() key used with the app dictionary exists in both", () => {
    const missing = [];
    for (const file of walk(srcRoot)) {
      const text = readFileSync(file, "utf8");
      // t() also arrives as a prop (ChannelChat), so scan everything except
      // the files whose t is a different table: whatsapp form validators
      // (error-code keys) and the marketing shell (marketing-i18n).
      const rel = path.relative(srcRoot, file);
      if ([
        "components/inbox/whatsapp/interactiveForm.js",
        "components/inbox/whatsapp/templateForm.js",
        "components/Layout.jsx",
        "lib/marketing-i18n.jsx",
      ].includes(rel)) continue;
      for (const m of text.matchAll(/\bt\(\s*["']([A-Za-z0-9_.\-]+)["']/g)) {
        const key = m[1];
        if (!(key in ar) || !(key in en)) {
          missing.push(`${path.relative(srcRoot, file)}: ${key}`);
        }
      }
    }
    expect(missing).toEqual([]);
  });
});
