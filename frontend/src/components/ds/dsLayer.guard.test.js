/**
 * ds.css layering guard (2026-12-23): every .ds-* rule must live inside
 * @layer components. Tailwind v4 orders theme < base < components <
 * utilities, so utilities written next to a .ds-* class (hidden, p-0,
 * w-full) win as authored. Unlayered, .ds-* beat every layered utility
 * — the trap that forced visibility wrappers around ds buttons and made
 * `ds-card p-0` silently keep its padding.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(
  path.join(process.cwd(), "src/components/ds/ds.css"),
  "utf8",
).replace(/\/\*[\s\S]*?\*\//g, "");

describe("ds.css cascade layer", () => {
  it("wraps every rule in a single @layer components block", () => {
    const open = css.indexOf("@layer components {");
    expect(open).toBeGreaterThanOrEqual(0);
    // Nothing but whitespace before the layer, one closing brace at end.
    expect(css.slice(0, open).trim()).toBe("");
    expect(css.trimEnd().endsWith("}")).toBe(true);
    expect(css.match(/@layer/g)).toHaveLength(1);
    // No .ds- selector outside the layer block.
    const firstRule = css.indexOf(".ds-");
    expect(firstRule).toBeGreaterThan(open);
    let depth = 0;
    for (const ch of css.slice(open)) {
      if (ch === "{") depth += 1;
      if (ch === "}") depth -= 1;
      expect(depth).toBeGreaterThanOrEqual(0);
    }
    expect(depth).toBe(0);
  });

  it("index.css still imports Tailwind, the source of the layer order", () => {
    const index = readFileSync(
      path.join(process.cwd(), "src/index.css"),
      "utf8",
    );
    expect(index).toContain('@import "tailwindcss"');
  });
});
