#!/usr/bin/env node
/**
 * Reference freeze — frontend mission phase 0 (2026-12-23).
 *
 * HAMED's rule: inbox + its channels and cashier pages/tables are the
 * polished reference and must not be restyled while every other page is
 * reworked to inherit their shape. This script hashes every non-test
 * source file in those areas into scripts/reference-freeze.json; the
 * Vitest guard (src/design/referenceFreeze.test.js) fails if any frozen
 * file changes, is added, or is removed.
 *
 * A deliberate reference change (bug fix, approved tweak) updates the
 * manifest in the same PR, with the reason in the PR description:
 *   node scripts/reference-freeze.mjs --write
 * An accidental restyle fails CI instead of silently drifting.
 */
import { createHash } from "node:crypto";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(here, "..");
export const MANIFEST_PATH = path.join(here, "reference-freeze.json");

/** Reference areas (audit class A, 2026-12-23). Exchange page files are
 *  deliberately excluded: phase 3 changes its breakpoint on purpose.
 *  Products catalog is class B, also excluded. */
export const REFERENCE_PREFIXES = [
  "src/cashier/",
  "src/components/inbox/",
  "src/components/instagram/",
  "src/components/facebook/",
  "src/pages/inbox/",
  "src/pages/instagram/",
  "src/pages/facebook/",
];
export const REFERENCE_FILES = ["src/pages/Inbox.jsx"];
export const REFERENCE_EXCLUDE = [
  "src/cashier/routes/_authed/exchanges.index.jsx",
  "src/cashier/components/exchanges/",
  // Products catalog (class B) and the files that exist only for it:
  // the size × colour matrix panel, its grouping logic, and its
  // expand-time detail read. ProductForm/new/edit stay frozen.
  "src/cashier/components/products/ProductsCatalogPage.jsx",
  "src/cashier/components/products/VariantMatrixPanel.jsx",
  "src/cashier/components/products/variantMatrix.js",
  "src/cashier/api/useProductMatrix.js",
];

export function isReference(rel) {
  if (/\.test\.[jt]sx?$/.test(rel)) return false;
  if (REFERENCE_EXCLUDE.some((p) => rel === p || rel.startsWith(p))) return false;
  return REFERENCE_FILES.includes(rel)
    || REFERENCE_PREFIXES.some((p) => rel.startsWith(p));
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

export async function computeManifest() {
  const manifest = {};
  for (const full of await walk(path.join(FRONTEND, "src"))) {
    const rel = path.relative(FRONTEND, full).split(path.sep).join("/");
    if (!isReference(rel)) continue;
    manifest[rel] = createHash("sha256").update(await readFile(full)).digest("hex");
  }
  return Object.fromEntries(Object.entries(manifest).sort(([a], [b]) => a.localeCompare(b)));
}

/** Pure diff so tests can prove drift is caught. */
export function diffManifest(current, frozen) {
  const changed = [], added = [], removed = [];
  for (const [file, hash] of Object.entries(current)) {
    if (!(file in frozen)) added.push(file);
    else if (frozen[file] !== hash) changed.push(file);
  }
  for (const file of Object.keys(frozen)) {
    if (!(file in current)) removed.push(file);
  }
  return { changed, added, removed };
}

async function main() {
  const manifest = await computeManifest();
  if (process.argv.includes("--write")) {
    await writeFile(MANIFEST_PATH, JSON.stringify(manifest, null, 2) + "\n");
    console.log(`reference-freeze: manifest written (${Object.keys(manifest).length} files)`);
    return;
  }
  let frozen = {};
  try { frozen = JSON.parse(await readFile(MANIFEST_PATH, "utf8")); } catch { /* missing = all added */ }
  const { changed, added, removed } = diffManifest(manifest, frozen);
  if (changed.length || added.length || removed.length) {
    console.error("reference-freeze: reference (inbox/cashier) files drifted:");
    for (const f of changed) console.error(`  changed: ${f}`);
    for (const f of added) console.error(`  added:   ${f}`);
    for (const f of removed) console.error(`  removed: ${f}`);
    console.error("If deliberate, run: node scripts/reference-freeze.mjs --write (same PR, reason stated).");
    process.exit(1);
  }
  console.log(`reference-freeze: ok (${Object.keys(manifest).length} reference files frozen)`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => { console.error(e); process.exit(1); });
}
