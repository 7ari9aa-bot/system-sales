import { readFile } from "node:fs/promises";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  computeManifest, diffManifest, isReference, MANIFEST_PATH,
} from "../../scripts/reference-freeze.mjs";

/**
 * Phase 0 reference freeze: inbox/channels + cashier must not drift
 * while the rest of the frontend is reworked (HAMED, 2026-12-23).
 * Deliberate reference change = regenerate the manifest in the same
 * PR (node scripts/reference-freeze.mjs --write) with the reason stated.
 */
describe("reference freeze (inbox + cashier)", () => {
  it("classifies reference, excluded B pages, and ordinary pages", () => {
    expect(isReference("src/cashier/routes/_authed/pos.jsx")).toBe(true);
    expect(isReference("src/components/inbox/ChannelChat.jsx")).toBe(true);
    expect(isReference("src/pages/Inbox.jsx")).toBe(true);
    // B targeted pages change on purpose in phase 3 — not frozen.
    expect(isReference("src/cashier/routes/_authed/exchanges.index.jsx")).toBe(false);
    expect(isReference("src/cashier/components/products/ProductsCatalogPage.jsx")).toBe(false);
    expect(isReference("src/cashier/components/products/VariantMatrixPanel.jsx")).toBe(false);
    expect(isReference("src/cashier/components/products/variantMatrix.js")).toBe(false);
    expect(isReference("src/cashier/api/useProductMatrix.js")).toBe(false);
    // …but the adjacent editor stays reference.
    expect(isReference("src/cashier/components/products/ProductForm.jsx")).toBe(true);
    expect(isReference("src/pages/Orders.jsx")).toBe(false);
    expect(isReference("src/cashier/routes/_authed/pos.test.jsx")).toBe(false);
  });

  it("diff catches changed, added and removed reference files", () => {
    const frozen = { "a.jsx": "1", "b.jsx": "2" };
    expect(diffManifest({ "a.jsx": "1", "b.jsx": "2" }, frozen))
      .toEqual({ changed: [], added: [], removed: [] });
    expect(diffManifest({ "a.jsx": "9", "c.jsx": "3" }, frozen))
      .toEqual({ changed: ["a.jsx"], added: ["c.jsx"], removed: ["b.jsx"] });
  });

  it("every frozen reference file still matches the manifest", async () => {
    const frozen = JSON.parse(await readFile(MANIFEST_PATH, "utf8"));
    expect(Object.keys(frozen).length).toBeGreaterThan(300);
    const current = await computeManifest();
    expect(diffManifest(current, frozen)).toEqual({ changed: [], added: [], removed: [] });
    expect(path.basename(MANIFEST_PATH)).toBe("reference-freeze.json");
  });
});
