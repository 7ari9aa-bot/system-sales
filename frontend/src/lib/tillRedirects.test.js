import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * Every item the menu can show has a screen behind it.
 *
 * The owner opened pages and got 404 twice for the same reason in two places: the till's
 * screens live under /cashier, while the menu, bookmarks and old links use their bare names
 * (/suppliers, /returns, /reports...). The host answered 404 before React booted (fixed in
 * `public-seo-routes.mjs`, pinned by `appPathPrefixes.test.js`) and, where the host did let the
 * browser through, the app fell to PageNotFound because it had no route for the bare name.
 *
 * This test is that audit, encoded: it reads the menu and the two route tables and fails when
 * a link the shop can click has no screen. Static on purpose — node environment, no browser.
 */

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

const APP = read("../App.jsx");
const CASHIER_APP = read("../applications/apparel/App.jsx");
const NAV_ITEMS = read("../applications/apparel/components/layout/navItems.js");

/** The till's own paths, from the cashier route table (`pos`, `inventory/movements`, ...). */
export function cashierPaths(source = CASHIER_APP) {
  const paths = new Set();
  const pattern = /<Route\s+path="([^":*][^"]*)"/g;
  let match;
  while ((match = pattern.exec(source)) !== null) paths.add(`/${match[1]}`);
  return paths;
}

/** Bare-name redirects App.jsx declares towards the till. */
export function tillRedirects(source = APP) {
  const pairs = [];
  const navigate =
    /<Route\s+path="(\/[^"]*)"\s+element=\{<Navigate\s+to="(\/cashier[^"]*)"\s+replace\s*\/>\}\s*\/>/g;
  let match;
  while ((match = navigate.exec(source)) !== null) pairs.push([match[1], match[2]]);
  return pairs;
}

/** Every `to:` the menu declares, children included. */
export function menuPaths(source = NAV_ITEMS) {
  const paths = [];
  const pattern = /\bto:\s*"(\/[^"]*)"/g;
  let match;
  while ((match = pattern.exec(source)) !== null) paths.push(match[1]);
  return paths;
}

describe("no menu item opens a page that is not there", () => {
  it("has a cashier screen for every menu path", () => {
    const screens = cashierPaths();
    const missing = menuPaths().filter((path) => !screens.has(path));
    expect(missing).toEqual([]);
  });

  it("reaches every menu path by its bare name too", () => {
    // The menu's own items are bare (`/suppliers`), so the app must answer on that name.
    const redirects = new Map(tillRedirects().map(([from, to]) => [from.replace(/\/\*$/, ""), to]));
    const missing = menuPaths().filter(
      (path) => !redirects.has(path) && !["/pos", "/products", "/inventory"].includes(path),
    );
    expect(missing).toEqual([]);
  });

  it("redirects into the till, never away from it", () => {
    const redirects = tillRedirects();
    expect(redirects.length).toBeGreaterThanOrEqual(12);
    for (const [from, to] of redirects) {
      expect(to.startsWith("/cashier/")).toBe(true);
      expect(from.startsWith("/cashier")).toBe(false);
    }
  });

  it("keeps the invoice id on an old /sales/<id> link", () => {
    expect(APP).toContain('path="/sales/:invoiceId" element={<LegacyInvoiceRedirect />}');
    expect(APP).toContain("/cashier/sales/${invoiceId}");
  });

  it("leaves no duplicate bare-name redirect", () => {
    const from = tillRedirects().map(([path]) => path);
    expect(new Set(from).size).toBe(from.length);
  });
});
