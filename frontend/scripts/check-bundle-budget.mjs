/**
 * Initial-load bundle budget (site-speed round, 2026-12-08).
 *
 * Parses dist/index.html for the assets a first visit must download
 * (entry + modulepreloads + stylesheet) and fails CI if their gzip weight
 * grows past budget, or if a language dictionary creeps back into the
 * initial set (dictionaries are per-language lazy chunks; only the active
 * one preloads via /dict-preload.js).
 *
 * Baseline before the round: 22 assets, 371KB gzip total (both language
 * dictionaries inside). After: 22 assets, ~283KB gzip + one dictionary
 * (~41-48KB) preloaded in parallel. Budgets sit ~5% above the after
 * numbers: raising them needs the same justification as raising any
 * ratchet — shrink something else, or get the owner's say.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";

const dist = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../dist");
const html = fs.readFileSync(path.join(dist, "index.html"), "utf8");
const refs = [...new Set([...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]))];
assert.ok(refs.length > 0, "no initial assets found in dist/index.html — build first");

let jsGzip = 0;
let totalGzip = 0;
const rows = [];
for (const ref of refs) {
  const data = fs.readFileSync(path.join(dist, ref));
  const gz = gzipSync(data, { level: 9 }).length;
  totalGzip += gz;
  if (ref.endsWith(".js")) jsGzip += gz;
  rows.push([ref, data.length, gz]);
}
rows.sort((a, b) => b[2] - a[2]);
for (const [ref, raw, gz] of rows.slice(0, 8)) {
  console.log(`${ref} raw=${raw} gzip=${gz}`);
}
console.log(`initial assets=${refs.length} jsGzip=${jsGzip} totalGzip=${totalGzip}`);

const JS_BUDGET = 245_000;
const TOTAL_BUDGET = 300_000;
assert.ok(jsGzip <= JS_BUDGET, `initial JS gzip ${jsGzip} exceeds budget ${JS_BUDGET}`);
assert.ok(totalGzip <= TOTAL_BUDGET, `initial total gzip ${totalGzip} exceeds budget ${TOTAL_BUDGET}`);

// Dictionaries must stay out of the initial set: exactly one preloads, by
// stored language, through the build-emitted dict-preload.js.
assert.equal(
  refs.some((ref) => /\/assets\/(ar|en)-[^/]+\.js$/.test(ref)),
  false,
  "a language dictionary is in the initial assets — it must stay a lazy chunk",
);
const dictPreload = fs.readFileSync(path.join(dist, "dict-preload.js"), "utf8");
assert.match(dictPreload, /"ar":"\/assets\/ar-[^"]+\.js"/, "dict-preload must name the ar chunk");
assert.match(dictPreload, /"en":"\/assets\/en-[^"]+\.js"/, "dict-preload must name the en chunk");
assert.ok(html.includes("/dict-preload.js"), "index.html must load dict-preload.js");

console.log("Bundle budget OK.");
