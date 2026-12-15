import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { checkCounts } from "../../scripts/design-guard.mjs";
import { contrastRatio, hslToRgb } from "../../scripts/design-baseline.mjs";

// Phase-1 acceptance: CI must actually reject a token bypass, and the
// designed dark theme must clear AA from the token definitions.
describe("design guard", () => {
  it("rejects a literal colour in a strict zone", () => {
    const v = checkCounts({ "src/components/ds/Thing.jsx": 1 }, {});
    expect(v).toHaveLength(1);
    expect(v[0].allowed).toBe(0);
  });
  it("rejects growth past the ratchet and any literal in a new file", () => {
    expect(checkCounts({ "src/pages/Old.jsx": 6 }, { "src/pages/Old.jsx": 5 })).toHaveLength(1);
    expect(checkCounts({ "src/pages/New.jsx": 1 }, {})).toHaveLength(1);
  });
  it("allows legacy debt at or below baseline and token files", () => {
    expect(checkCounts({ "src/pages/Old.jsx": 4 }, { "src/pages/Old.jsx": 5 })).toHaveLength(0);
    expect(checkCounts({ "src/design/tokens.css": 99 }, {})).toHaveLength(0);
    expect(checkCounts({ "src/components/inbox/channel-theme.css": 99 }, {})).toHaveLength(0);
  });
});

function parseTokens(css) {
  const blocks = {};
  for (const m of css.matchAll(/(:root(?:\.dark)?)\s*\{([^}]*)\}/g)) {
    const vars = {};
    for (const v of m[2].matchAll(/(--ds-[\w-]+)\s*:\s*([^;]+);/g)) vars[v[1]] = v[2].trim();
    blocks[m[1]] = { ...(blocks[m[1]] || {}), ...vars };
  }
  return blocks;
}
function resolve(vars, name, seen = new Set()) {
  const raw = vars[name];
  if (!raw || seen.has(name)) return null;
  seen.add(name);
  const hslVar = raw.match(/^hsl\(var\((--ds-[\w-]+)\)(?:\s*\/[^)]*)?\)$/);
  if (hslVar) {
    const triplet = vars[hslVar[1]];
    const p = triplet?.match(/([\d.]+)\s+([\d.]+)%\s+([\d.]+)%/);
    return p ? hslToRgb(+p[1], +p[2], +p[3]) : null;
  }
  const alias = raw.match(/^var\((--ds-[\w-]+)\)$/);
  return alias ? resolve(vars, alias[1], seen) : null;
}

describe("design tokens", () => {
  const css = readFileSync(path.join(process.cwd(), "src/design/tokens.css"), "utf8");
  const blocks = parseTokens(css);
  const pairs = [
    ["--ds-ink", "--ds-surface"], ["--ds-ink", "--ds-canvas"],
    ["--ds-ink-muted", "--ds-surface"], ["--ds-ink-muted", "--ds-canvas"],
    ["--ds-action-ink", "--ds-action"], ["--ds-action-soft-ink", "--ds-action-soft"],
    ["--ds-success", "--ds-success-soft"], ["--ds-warning", "--ds-warning-soft"],
    ["--ds-danger", "--ds-danger-soft"], ["--ds-danger-ink", "--ds-danger"],
    ["--ds-info", "--ds-info-soft"],
  ];
  for (const scope of [":root", ":root.dark"]) {
    it(`${scope} semantic pairs clear WCAG AA 4.5:1`, () => {
      const vars = { ...blocks[":root"], ...(scope === ":root.dark" ? blocks[":root.dark"] : {}) };
      for (const [fg, bg] of pairs) {
        const ratio = contrastRatio(resolve(vars, fg), resolve(vars, bg));
        expect(ratio, `${scope} ${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
  it("declares scales, densities and reduced motion", () => {
    for (const needle of ["--ds-text-xs: 12px", "--ds-space-4: 16px", "--ds-radius-lg",
      "--ds-motion-base: 200ms", '[data-density="work"]', '[data-density="record"]',
      "prefers-reduced-motion", "--ds-density-control: 44px"]) {
      expect(css).toContain(needle);
    }
  });
});
