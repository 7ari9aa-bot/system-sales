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
// the larger) dictionary + the route chunk's STATIC IMPORT CLOSURE
// (loading-review2: counting only the named chunk certified a load
// nobody experiences — /inbox's chunk is 8KB but its closure is
// 113KB). The dashboard additionally budgets its lazy chart chunk
// (SalesAreaChart, ~100KB gzip of recharts): it is below the KPI
// paint but every dashboard visit downloads it, so it is in the
// number, explicitly. Settings budgets layout closure + the default
// page (ShopSettings) closure. Budgets sit ~3% above the measured
// 2026-12-09 closures; raising one needs the same justification as
// any ratchet.
const dictChunks = JSON.parse(dictPreload.match(/var c=(\{[^}]+\})/)[1]);
const routeChunks = JSON.parse(dictPreload.match(/var r=(\{[^}]+\})/)[1]);
const gzipOf = (ref) => gzipSync(fs.readFileSync(path.join(dist, ref)), { level: 9 }).length;
const initialSet = new Set(refs);

/** Every /assets/*.js reachable from `start` via static imports. */
function staticClosure(start) {
  const seen = new Set();
  const stack = [start];
  while (stack.length) {
    const ref = stack.pop();
    if (seen.has(ref)) continue;
    seen.add(ref);
    const code = fs.readFileSync(path.join(dist, ref), "utf8");
    for (const m of code.matchAll(/(?:from\s*|import\s*)["']\.\/([^"']+\.js)["']/g)) {
      stack.push(`/assets/${m[1]}`);
    }
    for (const m of code.matchAll(/import["']\.\/([^"']+\.js)["']/g)) {
      stack.push(`/assets/${m[1]}`);
    }
  }
  return seen;
}

function chunkByName(pattern, label) {
  const file = fs.readdirSync(path.join(dist, "assets")).find((f) => pattern.test(f));
  assert.ok(file, `bundle budget: ${label} chunk not found in dist/assets`);
  return `/assets/${file}`;
}

const EXTRA_ROUTE_CHUNKS = {
  "/dashboard": () => chunkByName(/^SalesAreaChart-[^/]+\.js$/, "dashboard chart"),
  "/settings": () => chunkByName(/^ShopSettings-[^/]+\.js$/, "settings default page"),
};
const TRUE_LOAD_BUDGETS = {
  "/dashboard": 482_000,
  "/analytics": 382_000,
  "/inbox": 482_000,
  "/sales-assistant": 430_000,
  "/customers": 387_000,
  "/settings": 400_000,
};
for (const [route, budget] of Object.entries(TRUE_LOAD_BUDGETS)) {
  assert.ok(routeChunks[route], `dict-preload must name the ${route} chunk`);
  const closure = staticClosure(routeChunks[route]);
  if (EXTRA_ROUTE_CHUNKS[route]) {
    for (const ref of staticClosure(EXTRA_ROUTE_CHUNKS[route]())) closure.add(ref);
  }
  const extra = [...closure].filter((ref) => !initialSet.has(ref));
  const extraGzip = extra.reduce((sum, ref) => sum + gzipOf(ref), 0);
  const trueLoad = totalGzip + gzipOf(dictChunks.ar) + extraGzip;
  console.log(
    `true first load ${route} gzip=${trueLoad} budget=${budget} routeClosure=${extraGzip} files=${extra.length}`,
  );
  assert.ok(trueLoad <= budget, `true first load ${route} gzip ${trueLoad} exceeds budget ${budget}`);
}

console.log("Bundle budget OK.");
