#!/usr/bin/env node
/**
 * Design guard — elevation phase 1. The token system only stays a system
 * if bypassing it fails CI (plan §3.1: without a guard the overrides came
 * back within two rounds — that is what actually happened).
 *
 * Two rules:
 *  1. Strict zones (src/design/**, src/components/ds/**): zero literal
 *     colours, always. New system code has no excuse.
 *  2. Ratchet everywhere else: a file's literal-colour count may only go
 *     down against scripts/design-guard-baseline.json. Legacy debt is
 *     frozen, never grown; fixing a file lowers its baseline in the same
 *     PR (--write-baseline). A new file starts at zero.
 * Token files (raw values live there by design) and channel-replica
 * themes are exempt; tests/fixtures are exempt (they assert on colours).
 *
 * Usage: node scripts/design-guard.mjs [--write-baseline]
 */
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { countLiterals, TOKEN_FILES } from "./design-baseline.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(here, "..");
const SRC = path.join(FRONTEND, "src");
const BASELINE_PATH = path.join(here, "design-guard-baseline.json");

export const GUARD_TOKEN_FILES = [...TOKEN_FILES, "src/design/tokens.css"];
export const STRICT_PREFIXES = ["src/design/", "src/components/ds/"];

export function isExempt(rel) {
  if (GUARD_TOKEN_FILES.includes(rel)) return true;
  if (/\.test\.[jt]sx?$/.test(rel)) return true;
  if (rel.includes("__fixtures__/")) return true;
  return false;
}
export function isStrict(rel) {
  return STRICT_PREFIXES.some((p) => rel.startsWith(p)) && !GUARD_TOKEN_FILES.includes(rel);
}

/** Pure check so tests can prove a violation is rejected. */
export function checkCounts(counts, baseline) {
  const violations = [];
  for (const [file, count] of Object.entries(counts)) {
    if (isExempt(file)) continue;
    if (isStrict(file) && count > 0) {
      violations.push({ file, count, allowed: 0, reason: "strict zone: use design tokens" });
    } else if (count > (baseline[file] ?? 0)) {
      violations.push({ file, count, allowed: baseline[file] ?? 0, reason: "literal colours grew past the ratchet baseline" });
    }
  }
  return violations;
}

async function walk(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(full)));
    else if (/\.(jsx?|css)$/.test(entry.name)) out.push(full);
  }
  return out;
}

export async function scan() {
  const counts = {};
  for (const full of await walk(SRC)) {
    const rel = path.relative(FRONTEND, full).split(path.sep).join("/");
    if (isExempt(rel)) continue;
    const { total } = countLiterals(await readFile(full, "utf8"));
    if (total > 0) counts[rel] = total;
  }
  return counts;
}

async function main() {
  const counts = await scan();
  if (process.argv.includes("--write-baseline")) {
    const sorted = Object.fromEntries(Object.entries(counts).sort(([a], [b]) => a.localeCompare(b)));
    await writeFile(BASELINE_PATH, JSON.stringify(sorted, null, 2) + "\n");
    console.log(`design-guard: baseline written (${Object.keys(sorted).length} files, ${Object.values(sorted).reduce((a, b) => a + b, 0)} literals)`);
    return;
  }
  let baseline = {};
  try { baseline = JSON.parse(await readFile(BASELINE_PATH, "utf8")); } catch { /* missing = all zero */ }
  const violations = checkCounts(counts, baseline);
  const improved = Object.entries(baseline).filter(([f, n]) => (counts[f] ?? 0) < n);
  if (improved.length) {
    console.log(`design-guard: ${improved.length} file(s) improved — run --write-baseline to lock the gain in.`);
  }
  if (violations.length) {
    console.error("design-guard: literal colours outside tokens are not allowed to grow:");
    for (const v of violations) console.error(`  ${v.file}: ${v.count} literals (allowed ${v.allowed}) — ${v.reason}`);
    console.error("Use a semantic token (src/design/tokens.css) or a channel variable instead.");
    process.exit(1);
  }
  console.log(`design-guard: ok (${Object.values(counts).reduce((a, b) => a + b, 0)} legacy literals frozen by ratchet, strict zones clean)`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => { console.error(e); process.exit(1); });
}
