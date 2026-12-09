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
 *
 * Loading-root round (2026-12-09): the initial-assets number alone
 * certified a load nobody experiences — a real first load also
 * downloads the active dictionary and the route chunk (dashboard was
 * ~479KB gzip true vs 300KB "under budget"). The script now also
 * budgets the TRUE first load of the two main routes (initial +
 * Arabic dictionary + route chunk, names read from dict-preload.js).
 * Measured after the round: dashboard 359,215 / analytics 362,759
 * gzip; budgets sit ~3% above. Before the round dashboard true load
 * was ~479KB (Home chunk alone 108KB gzip of recharts).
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

// True first load per main route: initial assets + active (Arabic,
// the larger) dictionary + that route's chunk, as named by
// dict-preload.js — the bytes a first visit actually downloads.
const dictChunks = JSON.parse(dictPreload.match(/var c=(\{[^}]+\})/)[1]);
const routeChunks = JSON.parse(dictPreload.match(/var r=(\{[^}]+\})/)[1]);
const gzipOf = (ref) => gzipSync(fs.readFileSync(path.join(dist, ref)), { level: 9 }).length;
const TRUE_LOAD_BUDGETS = { "/dashboard": 370_000, "/analytics": 375_000 };
for (const [route, budget] of Object.entries(TRUE_LOAD_BUDGETS)) {
  assert.ok(routeChunks[route], `dict-preload must name the ${route} chunk`);
  const trueLoad = totalGzip + gzipOf(dictChunks.ar) + gzipOf(routeChunks[route]);
  console.log(`true first load ${route} gzip=${trueLoad} budget=${budget}`);
  assert.ok(trueLoad <= budget, `true first load ${route} gzip ${trueLoad} exceeds budget ${budget}`);
}

console.log("Bundle budget OK.");
