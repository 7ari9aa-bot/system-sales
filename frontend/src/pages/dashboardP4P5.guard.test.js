/**
 * P4/P5 (dashboard audit 2026-12-16) — the decisions, pinned:
 * P4: add-product is a light definition first (opening balance optional and
 * folded, quantities arrive via «وصلت بضاعة»); one product-entry path
 * (BatchProductIntake deleted); inventory has one primary action plus a
 * «المزيد» menu, filters ordered by merchant importance, and a summary
 * strip instead of four equal cards.
 * P5: no generated banner images, gradients, glow, glass, or decorative
 * Sparkles outside the assistant; the full-width page banner stays, solid.
 * Protected: inbox and POS/returns/exchange screens (and their logs'
 * banners) are untouched; «موقعي»/«النظرة العامة» stay (P1 guard).
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

const SRC = (rel) => fs.readFileSync(path.resolve(__dirname, rel), "utf8");
const exists = (rel) => fs.existsSync(path.resolve(__dirname, rel));

const LEDGER_PAGES = [
  "../cashier/components/products/ProductsCatalogPage.jsx",
  "../cashier/components/products/ProductEditorHero.jsx",
  "../cashier/components/labels/LabelsHero.jsx",
  "../cashier/routes/_authed/activity-log.jsx",
  "../cashier/routes/_authed/expenses.jsx",
  "../cashier/routes/_authed/inventory.movements.jsx",
  "../cashier/routes/_authed/purchases.jsx",
  "../cashier/routes/_authed/reports.jsx",
  "../cashier/routes/_authed/shifts.jsx",
  "../cashier/routes/_authed/supplier-returns.jsx",
  "../cashier/routes/_authed/suppliers.jsx",
  "../cashier/routes/_authed/labels.jsx",
];

describe("P5 identity — no AI-looking banners", () => {
  it("ledger/product pages carry no generated banner image", () => {
    for (const rel of LEDGER_PAGES) {
      expect(SRC(rel), rel).not.toContain("base44");
      expect(SRC(rel), rel).not.toContain("generated_");
    }
  });

  it("the full-width banner stays, solid, with a real title size", () => {
    const hero = SRC("../cashier/components/ui-kit/PageHero.jsx");
    expect(hero).toContain("min-h-[132px]");
    expect(hero).toContain('text-[22px]');
    expect(hero).not.toContain("linear-gradient");
    const styles = SRC("../cashier/components/products/formStyles.js");
    expect(styles).not.toContain("radial-gradient");
    expect(styles).not.toContain("linear-gradient");
    expect(styles).not.toContain("GLOW");
  });

  it("no decorative Sparkles in product/inventory/customers/settings surfaces", () => {
    for (const rel of [
      "../cashier/components/products/ProductForm.jsx",
      "../cashier/components/products/ProductImageCard.jsx",
      "../cashier/components/products/ProductPricingSection.jsx",
      "../cashier/components/purchases/SizeCurveModal.jsx",
      "../components/customers/CustomerDrawer.jsx",
      "../components/dashboard/TokenIndicator.jsx",
      "./settings/NotificationPreferences.jsx",
      "./settings/redesign/NotificationsSettings.jsx",
    ]) {
      expect(SRC(rel), rel).not.toContain("Sparkles");
    }
  });

  it("no duplicated card class string in the touched surfaces", () => {
    for (const rel of [
      "../cashier/routes/_authed/inventory.index.jsx",
      "../cashier/components/inventory/InventoryGridSkeleton.jsx",
      "./Customers.jsx",
    ]) {
      expect(SRC(rel), rel).not.toContain(
        "rounded-2xl border border-border rounded-2xl",
      );
    }
  });
});

describe("P4 product definition + inventory", () => {
  it("new product is definition-first; opening balance is optional and folded", () => {
    const pricing = SRC("../cashier/components/products/ProductPricingSection.jsx");
    expect(pricing).toContain("<details");
    expect(pricing).toContain("الأصل تعريف المنتج دون كمية");
    expect(pricing).toContain("وصلت بضاعة");
    const form = SRC("../cashier/components/products/ProductForm.jsx");
    expect(form).toContain("حفظ تعريف المنتج (دون كمية)");
    expect(form).not.toContain("5 موديلات");
    expect(exists("../cashier/components/products/BatchProductIntake.jsx")).toBe(false);
  });

  it("product summary is one line, not a card", () => {
    const summary = SRC("../cashier/components/products/ProductSummarySection.jsx");
    expect(summary).toContain("ملخص المخزون:");
    expect(summary).not.toContain("SECTION");
  });

  it("inventory: one primary action, the rest under «المزيد»", () => {
    const page = SRC("../cashier/routes/_authed/inventory.index.jsx");
    expect(page).toContain("بدء جرد فعلي");
    expect(page).toContain("المزيد");
    expect(page).toContain("DropdownMenu");
    for (const label of ["تصدير ملف CSV", "استيراد كميات من ملف", "سجل حركة الأصناف", "تخفيض موسم", "طباعة الباركود"]) {
      expect(page).toContain(label);
    }
    // Summary strip with scope, not four equal stat cards.
    expect(page).toContain("الأرقام للمتجر بالكامل");
    expect(page).not.toContain("lg:grid-cols-4");
  });

  it("stock filters are ordered by importance", () => {
    const filters = SRC("../cashier/components/inventory/StockFilters.jsx");
    const at = (label) => Math.max(filters.indexOf(`label="${label}"`), filters.indexOf(`>${label}</Label>`));
    expect(at("حالة الرصيد")).toBeGreaterThan(-1);
    expect(at("حالة الرصيد")).toBeLessThan(at("التصنيف"));
    expect(at("التصنيف")).toBeLessThan(at("المقاس"));
    expect(at("المقاس")).toBeLessThan(at("العلامة التجارية"));
    expect(at("العلامة التجارية")).toBeLessThan(at("الخامة"));
  });
});
