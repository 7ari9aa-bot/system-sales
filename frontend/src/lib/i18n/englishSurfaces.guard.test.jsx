/**
 * English-mode completeness for the surfaces Luna found still Arabic
 * (speed round 2, Worker B): dashboard sidebar sections/items, the
 * products catalog page, account page titles, and direction flipping
 * (settings sidebar + cashier root were hardcoded dir="rtl", so English
 * settings/cashier stayed right-to-left).
 */
import React from "react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ar from "./ar";
import en from "./en";
import { navGroups, toCashierNav } from "@/cashier/components/layout/navItems";

const ARABIC = /[\u0600-\u06FF]/;

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), getTokens: () => ({ session: true }) }));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "u1",
      full_name: "Test Owner",
      email: "owner@example.com",
      tenants: [{ id: "t1", name: "Test Shop", slug: "test-shop", role_code: "owner" }],
    },
    logout: vi.fn(),
  }),
}));
vi.mock("@/hooks/useSalesStats", () => ({ default: () => null }));
vi.mock("@/hooks/useAvatarUpload", () => ({
  default: () => ({ busy: false, pick: vi.fn(), remove: vi.fn(), inputRef: { current: null }, upload: vi.fn(), error: "", notice: "" }),
}));
vi.mock("@/lib/themeContext", () => ({ useTheme: () => ({ theme: "light", setTheme: vi.fn() }) }));
vi.mock("@/cashier/api/useCatalogList", () => ({
  PAGE_SIZE: 50,
  useBulkUpdateProducts: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDuplicateProduct: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyMutation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyOverview: () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() }),
  useCatalogPage: () => ({
    data: {
      rows: [{
        id: "p-1", title: "Test Shirt", slug: "tee", status: "active",
        priceFrom: 110, priceTo: 110, variantCount: 4, stockPieces: 9,
        skus: ["SKU-1"], season: null, material: null, categoryId: null, brandId: null, imageUrl: null,
      }],
      total: 1, hasMore: false,
    },
    isLoading: false, isFetching: false, isError: false,
  }),
  useSetProductStatus: () => ({ mutateAsync: vi.fn() }),
}));
vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useCategories: () => ({ data: [] }),
  useBrands: () => ({ data: [] }),
}));
vi.mock("@/cashier/api/useStock", () => ({ useStockSeasons: () => ({ data: [] }) }));

import Sidebar from "@/components/dashboard/Sidebar";
import SettingsRedesignSidebar from "@/components/settings/redesign/SettingsRedesignSidebar";
import ProductsCatalogPage from "@/cashier/components/products/ProductsCatalogPage";

const render = (lang, node, path = "/dashboard") =>
  renderToStaticMarkup(
    <I18nProvider forceLang={lang}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </I18nProvider>,
  );

describe("sidebar i18n", () => {
  it("every cashier section/item/child key exists in both dictionaries with non-Arabic English", () => {
    const keys = [];
    for (const group of toCashierNav()) {
      keys.push(group.titleKey);
      for (const item of group.items) {
        keys.push(item.labelKey);
        for (const child of item.children) keys.push(child.labelKey);
      }
    }
    expect(keys.every(Boolean)).toBe(true);
    for (const key of keys) {
      expect(ar[key], key).toBeTruthy();
      expect(en[key], key).toBeTruthy();
      expect(en[key], key).not.toMatch(ARABIC);
    }
    expect(navGroups.length).toBeGreaterThan(0);
  });

  it("English sidebar renders no Arabic nav labels and reads LTR", () => {
    const html = render("en", <Sidebar open={false} />);
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("Products");
    expect(html).toContain("Shifts &amp; safe");
    expect(html).not.toMatch(ARABIC);
    // Inventory children only render while Stock is the active item.
    const stock = render("en", <Sidebar open={false} />, "/cashier/inventory");
    expect(stock).toContain("Stock movements");
    expect(stock).not.toMatch(ARABIC);
  });

  it("Arabic sidebar still renders Arabic and reads RTL", () => {
    const html = render("ar", <Sidebar open={false} />);
    expect(html).toContain('dir="rtl"');
    expect(html).toContain("المنتجات");
  });
});

describe("products catalog i18n", () => {
  it("English catalog renders English chrome (shop currency sign aside)", () => {
    const html = render("en", <ProductsCatalogPage />, "/cashier/products");
    expect(html).toContain("Products");
    expect(html).toContain("Add product");
    expect(html).toContain("Available for sale");
    expect(html).toContain("Search by name, colour, size, or code");
    // priceRangeLabel still appends the shop currency sign in both
    // languages — a known residual, not catalog chrome.
    expect(html.replaceAll("ج.م", "")).not.toMatch(ARABIC);
  });

  it("Arabic catalog keeps the Arabic source strings", () => {
    const html = render("ar", <ProductsCatalogPage />, "/cashier/products");
    expect(html).toContain("المنتجات");
    expect(html).toContain("متاح للبيع");
  });
});

describe("account titles i18n", () => {
  it("every rd.account key the account page uses exists in both, English has no Arabic", () => {
    const src = readFileSync(new URL("../../pages/settings/redesign/AccountSettings.jsx", import.meta.url), "utf8");
    const keys = [...src.matchAll(/\bt\("(rd\.account\.[A-Za-z0-9_.]+)"/g)].map((m) => m[1]);
    expect(keys.length).toBeGreaterThan(15);
    for (const key of new Set(keys)) {
      expect(ar[key], key).toBeTruthy();
      expect(en[key], key).toBeTruthy();
      expect(en[key], key).not.toMatch(ARABIC);
    }
    expect(src).not.toMatch(/title="[^"]*[\u0600-\u06FF]/);
    expect(src).not.toMatch(/desc="[^"]*[\u0600-\u06FF]/);
  });
});

describe("direction flips with language", () => {
  const settingsSidebar = (lang) =>
    render(lang, <SettingsRedesignSidebar user={{ full_name: "Owner", email: "o@example.com" }} access={{ roleCode: "owner" }} />, "/settings/shop");

  it("settings sidebar is LTR in English, RTL in Arabic", () => {
    const enHtml = settingsSidebar("en");
    expect(enHtml).toContain("Settings sections");
    expect(enHtml).not.toContain('dir="rtl"');
    expect(enHtml).toContain('dir="ltr"');
    expect(settingsSidebar("ar")).toContain('dir="rtl"');
  });

  it("cashier root direction follows the language, not a hardcoded rtl", () => {
    const src = readFileSync(new URL("../../cashier/CashierApp.jsx", import.meta.url), "utf8");
    expect(src).not.toContain('dir="rtl"');
    expect(src).toContain('useOptionalLang() === "ar" ? "rtl" : "ltr"');
  });

  it("settings search placeholder fits and its padding is logical", () => {
    expect(en["settings.redesign.search.placeholder"].length).toBeLessThanOrEqual(42);
    const css = readFileSync(new URL("../../components/settings/redesign/redesign.css", import.meta.url), "utf8");
    const input = css.match(/\.rs-search-input \{[^}]*\}/)[0];
    expect(input).toContain("padding-inline-start: 34px");
    expect(input).not.toMatch(/padding: 0 42px/);
  });
});
