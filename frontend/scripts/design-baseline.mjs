#!/usr/bin/env node
/**
 * Design baseline report — phase 0 (stabilise & measure) of the design
 * elevation plan. See docs/design/page-archetypes.md.
 *
 * REPORTING ONLY. This script exits 0 even when it finds problems, so CI
 * can publish the numbers without gating merges on a baseline we have not
 * fixed yet. `--strict` is the future gate (contrast AA failures only);
 * it is deliberately not wired into CI until the token system lands.
 *
 * What it measures, and its honest limits:
 * - Literal colours outside token files: hex / rgb() / hsl() literals and
 *   Tailwind palette classes, counted textually per area and file. It
 *   cannot see colours computed at runtime, and a literal inside a
 *   comment counts — treat totals as an upper bound and a trend line,
 *   not a verdict on any single line.
 * - Contrast: WCAG ratios for the foreground/background token pairs each
 *   theme scope defines (HSL channel tokens). Pairs a scope does not
 *   define are reported as missing, never guessed.
 * - Touch targets: a static proxy — Tailwind h-/w-/size- classes and CSS
 *   heights below 44px (mobile) / 40px (operations). Real layout can
 *   grow or shrink a target; the screenshot pass is the visual check.
 * - Small text: font sizes under 12px (the plan's functional floor).
 * - Screenshots (--screenshots): public + auth routes, light/dark,
 *   desktop/mobile, against BASE_URL (default the vite preview port).
 *   Protected pages need a data environment (mock API or a test backend)
 *   and are listed as not photographed instead of faking coverage.
 *
 * Usage:
 *   node scripts/design-baseline.mjs [--out DIR] [--screenshots] [--strict]
 * Env: BASE_URL, CHROMIUM_PATH (executable for playwright-core).
 */
import { mkdir, readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(here, "..");
const SRC = path.join(FRONTEND, "src");

/** Files allowed to hold raw colour values: token definitions and the
 *  channel-replica themes (WhatsApp & friends keep their own palette by
 *  design — plan rule: replica inside the channel). */
export const TOKEN_FILES = [
  "src/index.css",
  "src/cashier/cashier.css",
  "src/components/settings/ui/tokens.css",
  "src/components/inbox/whatsapp/whatsapp-theme.css",
  "src/components/inbox/channel-theme.css",
];

const AREAS = [
  ["cashier", /^src\/cashier\//],
  ["settings", /^src\/(pages\/settings|components\/settings)\//],
  ["inbox-channels", /^src\/(pages\/(inbox|instagram|facebook)|components\/(inbox|instagram|facebook))\//],
  ["brand-marketing", /^src\/pages\/brandMarketing\//],
  ["public-marketing", /^src\/pages\/fhrist\//],
  ["dashboard-pages", /^src\/pages\//],
  ["components", /^src\/components\//],
  ["voice", /^src\/voice\//],
  ["other", /^src\//],
];

const PALETTE =
  "(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)";
const LITERAL_PATTERNS = {
  hex: /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b/g,
  rgb: /\brgba?\s*\(/g,
  // hsl(var(--token)) is the token system working as intended, not a literal.
  hsl: /\bhsla?\s*\(\s*(?!var\()/g,
  paletteClass: new RegExp(
    `\\b(?:bg|text|border|ring|fill|stroke|from|via|to|divide|outline|decoration)-${PALETTE}-\\d{2,3}\\b`,
    "g",
  ),
};

export function countLiterals(text) {
  // Hex fallbacks inside var(--token, #hex) duplicate a token value; they
  // are counted in `hex` and also broken out so the trend can separate
  // "hard-coded colour" from "token with a stale copy attached".
  const fallbackHex = (text.match(/var\(--[\w-]+,\s*#[0-9a-fA-F]{3,8}\b/g) || []).length;
  const counts = { fallbackHex };
  let total = 0;
  for (const [name, re] of Object.entries(LITERAL_PATTERNS)) {
    counts[name] = (text.match(re) || []).length;
    total += counts[name];
  }
  return { ...counts, total };
}

/** Tailwind spacing classes below the touch floors. h-11 = 44px exactly. */
export function countSmallTargets(text) {
  const byPx = {};
  let under44 = 0;
  let under40 = 0;
  const add = (px) => {
    if (px >= 44) return;
    byPx[px] = (byPx[px] || 0) + 1;
    under44 += 1;
    if (px < 40) under40 += 1;
  };
  // Height only: w- classes are mostly icons and layout widths, and
  // counting them drowned the signal. size- sets both, so it stays.
  for (const m of text.matchAll(/\b(?:h|min-h|size)-(\d+(?:\.\d+)?)\b/g)) {
    add(Number(m[1]) * 4);
  }
  for (const m of text.matchAll(/\b(?:h|min-h|size)-\[(\d+(?:\.\d+)?)px\]/g)) {
    add(Number(m[1]));
  }
  return { under44, under40, byPx };
}

export function countSmallText(text) {
  let under12 = 0;
  let at11 = 0;
  const add = (px) => {
    if (px < 12) under12 += 1;
    if (px === 11) at11 += 1;
  };
  for (const m of text.matchAll(/\btext-\[(\d+(?:\.\d+)?)px\]/g)) add(Number(m[1]));
  for (const m of text.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)) add(Number(m[1]));
  return { under12, at11 };
}

/* ------------------------------------------------------------- contrast */

export function hslToRgb(h, s, l) {
  const sn = s / 100;
  const ln = l / 100;
  const k = (n) => (n + h / 30) % 12;
  const a = sn * Math.min(ln, 1 - ln);
  const f = (n) => ln - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [f(0), f(8), f(4)];
}

export function contrastRatio(rgbA, rgbB) {
  const lum = (rgb) =>
    rgb
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
      .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
  const [hi, lo] = [lum(rgbA), lum(rgbB)].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
}

/** Parse `--name: H S% L%;` tokens out of each top-level block in a CSS
 *  file, keyed by the block's selector. Only blocks that define at least
 *  a background and a foreground are returned — those are theme scopes. */
export function parseTokenScopes(css) {
  const scopes = [];
  const noComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of noComments.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selector = m[1].trim().replace(/\s+/g, " ");
    const tokens = {};
    for (const t of m[2].matchAll(/--([\w-]+):\s*(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%\s*;/g)) {
      tokens[t[1]] = hslToRgb(Number(t[2]), Number(t[3]), Number(t[4]));
    }
    for (const t of m[2].matchAll(/--([\w-]+):\s*#([0-9a-fA-F]{6})\b/g)) {
      const n = parseInt(t[2], 16);
      tokens[t[1]] = [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
    }
    if ((tokens.background && tokens.foreground) || (tokens["wa-text"] && tokens["wa-bg-panel"])) {
      scopes.push({ selector, tokens });
    }
  }
  return scopes;
}

const CONTRAST_PAIRS = [
  ["foreground", "background"],
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["muted-foreground", "background"],
  ["muted-foreground", "muted"],
  ["primary-foreground", "primary"],
  ["secondary-foreground", "secondary"],
  ["accent-foreground", "accent"],
  ["destructive-foreground", "destructive"],
  ["sidebar-foreground", "sidebar-background"],
  ["wa-text", "wa-bg-panel"],
  ["wa-text", "wa-bg-chat"],
  ["wa-text-secondary", "wa-bg-panel"],
  ["wa-text-faint", "wa-bg-panel"],
];

export function contrastReport(scopes) {
  return scopes.map(({ selector, tokens }) => ({
    selector,
    pairs: CONTRAST_PAIRS.filter(([fg, bg]) => tokens[fg] && tokens[bg]).map(([fg, bg]) => {
      const ratio = contrastRatio(tokens[fg], tokens[bg]);
      return { pair: `${fg} on ${bg}`, ratio: Number(ratio.toFixed(2)), aa: ratio >= 4.5 };
    }),
  }));
}

/* ------------------------------------------------------------ scanning */

async function walk(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(full)));
    else out.push(full);
  }
  return out;
}

const isScannable = (rel) =>
  /\.(js|jsx|css)$/.test(rel) &&
  !/\.test\.(js|jsx)$/.test(rel) &&
  !rel.includes("__fixtures__") &&
  !TOKEN_FILES.includes(rel);

export async function scanSource() {
  const files = (await walk(SRC)).map((f) => path.relative(FRONTEND, f)).filter(isScannable);
  const perFile = [];
  const perArea = {};
  const totals = { literals: 0, under44: 0, under40: 0, smallText: 0, text11: 0 };
  for (const rel of files) {
    const text = await readFile(path.join(FRONTEND, rel), "utf8");
    const literals = countLiterals(text);
    const targets = countSmallTargets(text);
    const small = countSmallText(text);
    if (literals.total || targets.under44 || small.under12) {
      perFile.push({ file: rel, literals, targets, smallText: small });
    }
    const area = AREAS.find(([, re]) => re.test(rel))[0];
    perArea[area] ??= { files: 0, literals: 0, under44: 0, smallText: 0 };
    perArea[area].files += 1;
    perArea[area].literals += literals.total;
    perArea[area].under44 += targets.under44;
    perArea[area].smallText += small.under12;
    totals.literals += literals.total;
    totals.under44 += targets.under44;
    totals.under40 += targets.under40;
    totals.smallText += small.under12;
    totals.text11 += small.at11;
  }
  perFile.sort((a, b) => b.literals.total - a.literals.total);
  return { filesScanned: files.length, totals, perArea, topFiles: perFile.slice(0, 25) };
}

export async function scanContrast() {
  const scopes = [];
  for (const rel of TOKEN_FILES) {
    const css = await readFile(path.join(FRONTEND, rel), "utf8").catch(() => "");
    for (const scope of parseTokenScopes(css)) scopes.push({ file: rel, ...scope });
  }
  return contrastReport(scopes).map((r, i) => ({ file: scopes[i].file, ...r }));
}

/* ---------------------------------------------------------- screenshots */

export const SHOT_ROUTES = [
  "/",
  "/eg/ar",
  "/eg/ar/product",
  "/eg/ar/pricing",
  "/eg/ar/assistant",
  "/login",
  "/register",
];

/** Protected pages: photographed only with a data environment; listed so
 *  the gap is explicit in every report. */
export const UNSHOT_ROUTES = [
  "/dashboard",
  "/cashier/pos",
  "/cashier/sales",
  "/cashier/products",
  "/inbox",
  "/customers",
  "/analytics",
  "/sales-assistant",
  "/brand-marketing",
  "/brand-marketing/review",
  "/settings/shop",
  "/settings/channels",
  "/settings/plans",
];

async function takeScreenshots(outDir) {
  const base = process.env.BASE_URL || "http://127.0.0.1:4173";
  const shotsDir = path.join(outDir, "screenshots");
  await mkdir(shotsDir, { recursive: true });
  const result = { base, taken: [], failed: [] };
  let chromium;
  try {
    ({ chromium } = await import("playwright-core"));
  } catch {
    result.failed.push({ route: "*", error: "playwright-core is not installed (run npm ci)" });
    return result;
  }
  const browser = await chromium
    .launch({ executablePath: process.env.CHROMIUM_PATH || undefined })
    .catch((e) => {
      result.failed.push({ route: "*", error: `chromium launch failed: ${e.message}` });
      return null;
    });
  if (!browser) return result;
  const viewports = [
    ["desktop", { width: 1440, height: 900 }],
    ["mobile", { width: 390, height: 844 }],
  ];
  for (const theme of ["light", "dark"]) {
    for (const [vpName, viewport] of viewports) {
      const context = await browser.newContext({ viewport, colorScheme: theme });
      await context.addInitScript((t) => {
        try {
          localStorage.setItem("salesos.theme", t);
        } catch {
          /* storage may be unavailable; colorScheme still applies */
        }
      }, theme);
      const page = await context.newPage();
      for (const route of SHOT_ROUTES) {
        const slug = route === "/" ? "root" : route.replace(/^\//, "").replace(/\//g, "-");
        const file = `${slug}--${theme}--${vpName}.png`;
        try {
          await page.goto(`${base}${route}`, { waitUntil: "domcontentloaded", timeout: 20000 });
          await page.waitForTimeout(800);
          await page.screenshot({ path: path.join(shotsDir, file) });
          result.taken.push(file);
        } catch (e) {
          result.failed.push({ route, theme, viewport: vpName, error: e.message });
        }
      }
      await context.close();
    }
  }
  await browser.close();
  return result;
}

/* --------------------------------------------------------------- report */

function toMarkdown(report) {
  const { scan, contrast, screenshots } = report;
  const lines = [
    "# Design baseline report",
    "",
    `Generated ${report.generatedAt} from ${report.commit}. Reporting only — not a gate.`,
    "Method and limits: header of `frontend/scripts/design-baseline.mjs`.",
    "",
    "## Totals",
    "",
    `- Files scanned: ${scan.filesScanned} (tests, fixtures and token files excluded)`,
    `- Literal colours outside token files: **${scan.totals.literals}**`,
    `- Touch-target classes under 44px: **${scan.totals.under44}** (under 40px: ${scan.totals.under40})`,
    `- Font sizes under 12px: **${scan.totals.smallText}** (exactly 11px: ${scan.totals.text11})`,
    "",
    "## By area",
    "",
    "| Area | Files | Literal colours | Targets <44px | Text <12px |",
    "|---|---|---|---|---|",
    ...Object.entries(scan.perArea)
      .sort((a, b) => b[1].literals - a[1].literals)
      .map(([a, v]) => `| ${a} | ${v.files} | ${v.literals} | ${v.under44} | ${v.smallText} |`),
    "",
    "## Top files by literal colours",
    "",
    "| File | Total | Hex | of which var() fallbacks | rgb | hsl | Palette classes |",
    "|---|---|---|---|---|---|---|",
    ...scan.topFiles.map(
      (f) =>
        `| \`${f.file}\` | ${f.literals.total} | ${f.literals.hex} | ${f.literals.fallbackHex} | ${f.literals.rgb} | ${f.literals.hsl} | ${f.literals.paletteClass} |`,
    ),
    "",
    "## Token contrast (WCAG AA text = 4.5:1)",
    "",
  ];
  for (const scope of contrast) {
    lines.push(`### \`${scope.file}\` — \`${scope.selector}\``, "");
    lines.push("| Pair | Ratio | AA |", "|---|---|---|");
    for (const p of scope.pairs) lines.push(`| ${p.pair} | ${p.ratio}:1 | ${p.aa ? "pass" : "**FAIL**"} |`);
    lines.push("");
  }
  lines.push("## Screenshots", "");
  if (screenshots) {
    lines.push(
      `Base: ${screenshots.base}. Taken: ${screenshots.taken.length}. Failed: ${screenshots.failed.length}.`,
      "",
      ...screenshots.taken.map((f) => `- \`screenshots/${f}\``),
      ...screenshots.failed.map((f) => `- FAILED ${f.route} ${f.theme ?? ""} ${f.viewport ?? ""}: ${f.error}`),
      "",
    );
  } else {
    lines.push("Not requested (run with `--screenshots` against a served build).", "");
  }
  lines.push(
    "Protected pages not photographed (need a data environment):",
    ...UNSHOT_ROUTES.map((r) => `- \`${r}\``),
    "",
  );
  return lines.join("\n");
}

async function main() {
  const args = process.argv.slice(2);
  const outIdx = args.indexOf("--out");
  const outDir = path.resolve(outIdx >= 0 ? args[outIdx + 1] : path.join(FRONTEND, "design-baseline-report"));
  await mkdir(outDir, { recursive: true });
  const scan = await scanSource();
  const contrast = await scanContrast();
  const screenshots = args.includes("--screenshots") ? await takeScreenshots(outDir) : null;
  const report = {
    generatedAt: new Date().toISOString(),
    commit: process.env.GITHUB_SHA || "local",
    scan,
    contrast,
    screenshots,
    unshotRoutes: UNSHOT_ROUTES,
  };
  await writeFile(path.join(outDir, "design-baseline.json"), JSON.stringify(report, null, 2));
  const md = toMarkdown(report);
  await writeFile(path.join(outDir, "design-baseline.md"), md);
  console.log(md);
  const aaFailures = contrast.flatMap((s) => s.pairs).filter((p) => !p.aa).length;
  if (args.includes("--strict") && aaFailures > 0) {
    console.error(`--strict: ${aaFailures} token pair(s) below AA 4.5:1`);
    process.exit(1);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => {
    // Reporting must never break a build by accident: surface the error
    // loudly, but only --strict turns findings into a failing gate.
    console.error(`design-baseline failed to run: ${e.stack || e}`);
    process.exit(process.argv.includes("--strict") ? 1 : 0);
  });
}
