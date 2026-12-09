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

// Landing round (2026-12-09) ratchet: dashboard providers/layout/voice
// left the entry, so initial JS fell ~223KB -> ~85KB gzip. Budgets sit
// ~10% above the measured numbers.
const JS_BUDGET = 95_000;
const TOTAL_BUDGET = 150_000;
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
// Transitive static imports of a chunk (its lazy deps are NOT counted:
// they download only when that code path renders).
function staticDeps(entry) {
  const seen = new Set();
  const queue = [entry];
  while (queue.length) {
    const ref = queue.pop();
    if (seen.has(ref) || refs.includes(ref)) continue;
    seen.add(ref);
    const src = fs.readFileSync(path.join(dist, ref), "utf8");
    for (const m of src.matchAll(/(?:from|import)\s*["']\.\/([^"']+\.js)["']/g)) {
      queue.push(`/assets/${m[1]}`);
    }
  }
  return [...seen];
}
const gzipOfAll = (list) => list.reduce((sum, ref) => sum + gzipOf(ref), 0);
const chunkByPrefix = (prefix) => {
  const name = fs.readdirSync(path.join(dist, "assets")).find((f) => f.startsWith(prefix));
  assert.ok(name, `chunk ${prefix}* must exist in dist/assets`);
  return `/assets/${name}`;
};

const providersChunk = dictPreload.match(/var providers="([^"]+)"/)?.[1];
assert.ok(providersChunk, "dict-preload must name the AppProviders chunk");
// Dashboard/auth first load also downloads the provider stack and the
// dashboard shell chunks (lazy since the landing round, preloaded in
// parallel) — count them or the budget certifies a load nobody gets.
const appShell = gzipOfAll([
  ...new Set([
    ...staticDeps(providersChunk),
    ...staticDeps(chunkByPrefix("DashboardLayout-")),
    ...staticDeps(chunkByPrefix("ProtectedRoute-")),
  ]),
]);
const TRUE_LOAD_BUDGETS = { "/dashboard": 370_000, "/analytics": 375_000 };
for (const [route, budget] of Object.entries(TRUE_LOAD_BUDGETS)) {
  assert.ok(routeChunks[route], `dict-preload must name the ${route} chunk`);
  const trueLoad = totalGzip + gzipOf(dictChunks.ar) + gzipOf(routeChunks[route]) + appShell;
  console.log(`true first load ${route} gzip=${trueLoad} budget=${budget}`);
  assert.ok(trueLoad <= budget, `true first load ${route} gzip ${trueLoad} exceeds budget ${budget}`);
}

// Landing true first load (2026-12-09): initial assets + the Fihrist chunk
// and its static deps + the two decorative lazy chunks it mounts. NO
// dashboard dictionary and NO dashboard providers — marketing renders from
// its own copy; if either creeps back, this number jumps ~80KB and fails.
// Before the round: ~545KB gzip (604KB-raw Fihrist chunk with every
// subpage + all blog bodies, dictionary awaited, dashboard chrome eager).
// After: ~165KB total, ~114KB of it JS (target: landing JS <= 120KB gzip).
const marketingChunk = dictPreload.match(/var marketing="([^"]+)"/)?.[1];
assert.ok(marketingChunk, "dict-preload must name the marketing chunk");
const landingChunks = [
  ...new Set([
    ...staticDeps(marketingChunk),
    ...staticDeps(chunkByPrefix("InteractiveBackground-")),
    ...staticDeps(chunkByPrefix("Spotlight-")),
  ]),
];
const landingLoad = totalGzip + gzipOfAll(landingChunks);
const LANDING_BUDGET = 175_000;
console.log(`true first load / (landing) gzip=${landingLoad} budget=${LANDING_BUDGET}`);
assert.ok(landingLoad <= LANDING_BUDGET, `landing true first load gzip ${landingLoad} exceeds budget ${LANDING_BUDGET}`);

console.log("Bundle budget OK.");
