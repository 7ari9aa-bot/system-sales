import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { APP_PATH_PREFIXES } from "./public-seo-routes.mjs";

/**
 * A screen can be perfect inside the app and still answer 404 in the browser.
 *
 * `vercel.mjs` sends only the paths whose FIRST segment is in APP_PATH_PREFIXES to
 * index.html; everything else gets the static 404 page before React ever boots. That is
 * deliberate (a mistyped URL must not answer 200 with the home page), but it means the
 * list is a second route table, written by hand, that has to agree with App.jsx. It did
 * not: /returns, /suppliers, /purchases, /labels, /reports, /shifts, /install and the rest
 * of the till were all reachable in the app and 404 at the host.
 *
 * So this test reads the real route table and refuses a first segment the host forgot. It
 * is static: no browser, no server, no CI.
 */

const APP = readFileSync(new URL("../App.jsx", import.meta.url), "utf8");

/**
 * Paths React answers on that are NOT the application: the public marketing site renders
 * them from prerendered files, so they never need the SPA fallback, and adding them here
 * would only widen what answers with the app shell.
 */
const MARKETING = new Set([
  "product", "conversations", "assistant", "automation", "pricing", "security", "privacy",
  "terms", "data-deletion", "contact-sales", "support", "download", "mobile", "solutions",
  "blog", "apps", "eg", "sa", "ae",
]);

/** The first segment of every path App.jsx declares, dynamic and wildcard routes aside. */
export function appRouteHeads(source = APP) {
  const heads = new Set();
  const pattern = /<Route\s+[^>]*path="(\/[^"]*)"/gs;
  let match;
  while ((match = pattern.exec(source)) !== null) {
    const head = match[1].replace(/^\//, "").split("/")[0];
    if (!head || head.startsWith(":") || head === "*") continue;
    heads.add(head);
  }
  return heads;
}

describe("the host's SPA fallback covers the app's own screens", () => {
  it("sends every application path to the shell", () => {
    const missing = [...appRouteHeads()].filter(
      (head) => !MARKETING.has(head) && !APP_PATH_PREFIXES.includes(head),
    );
    expect(missing).toEqual([]);
  });

  it("still has the till's screens, which is what 404'd", () => {
    for (const head of [
      "cashier", "returns", "exchanges", "shifts", "sales", "expenses", "reports",
      "activity-log", "labels", "suppliers", "purchases", "supplier-returns", "install",
    ]) {
      expect(APP_PATH_PREFIXES).toContain(head);
    }
  });

  it("does not fall back to index.html for a marketing-only address", () => {
    // A soft 404 (200 + home page) is what the narrow list exists to prevent.
    for (const head of ["pricing", "blog", "privacy"]) {
      expect(APP_PATH_PREFIXES).not.toContain(head);
    }
  });
});
