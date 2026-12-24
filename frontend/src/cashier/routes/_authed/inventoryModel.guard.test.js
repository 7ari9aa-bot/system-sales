import { readFileSync, existsSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Inventory page = approved model (inventory-page/index.html, 2026-12-24):
// white fill-screen, compact hero, one important card, tabs, filters
// distributed across the width, internal table scroll. Branch transfers / channel allocation
// were removed by the owner and must not come back.
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const page = read("./inventory.index.jsx");

describe("inventory model guard", () => {
  it("white fill-screen with compact hero", () => {
    expect(page).toContain("flex h-full min-h-0");
    expect(page).toContain("bg-white");
    expect(page).toContain("PageHero compact");
    expect(page).not.toContain("bg-muted");
    expect(page).not.toContain("#A94C08");
    expect(page).not.toContain("#F4F1EC");
  });
  it("one important card, tabs, distributed filters, fill table", () => {
    expect(page).toContain("bg-[#0d5c52]");
    expect(page).toContain("أقسام المخزون");
    // Filters wrap and share the width; none hides behind a horizontal
    // scroll and search does not swallow the void alone.
    expect(page).toContain('aria-label="فلاتر المخزون"');
    expect(page).not.toContain("flex-nowrap");
    expect(page).toContain("overflow-x-auto"); // tabs strip only
    expect(page).toContain("min-h-0 flex-1");
  });
  it("size and colour filters are on screen, empty lists say why", () => {
    expect(page).toContain('id="inv-size"');
    expect(page).toContain('id="inv-color"');
    expect(page).toContain("لا تصنيفات بعد");
    expect(page).toContain("تصفية مفعّلة");
  });
  it("no branch transfers anywhere in the UI", () => {
    expect(page).not.toContain("inventory/transfers");
    expect(page).not.toContain("تحويلات الفروع");
    expect(existsSync(new URL("./inventory.transfers.jsx", import.meta.url))).toBe(false);
    const nav = read("../../components/layout/navItems.js");
    expect(nav).not.toContain("/inventory/transfers");
    const app = read("../../CashierApp.jsx");
    expect(app).toContain('path="inventory/transfers" element={<Navigate');
  });
  it("first-day state points at purchases, never zeros", () => {
    expect(page).toContain("لسه مفيش بضاعة في المخزون");
    expect(page).toContain("/cashier/purchases");
  });
});
