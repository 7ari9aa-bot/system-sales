// @vitest-environment jsdom
/**
 * Live-review round 2 (worker B): shop + returns settings were fully
 * Arabic in English mode (main RTL Arabic, sidebar English), and the
 * English dashboard wrote «ج.م»/«دولار». This guard pins:
 *  - the converted settings surfaces carry no hardcoded Arabic UI text
 *    (comments and t(key, "arabic fallback") are the only exceptions);
 *  - every dynamic dictionary key (registry clusters, search entries)
 *    exists in both dictionaries with non-Arabic English;
 *  - shop/returns actually render English under forceLang="en";
 *  - the provider syncs data-lang before children format currency.
 */
import React from "react";
import { readFileSync } from "node:fs";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ar from "./ar";
import en from "./en";
import { formatCurrency } from "@/lib/regional";
import { settingsSearchEntries } from "@/components/settings/redesign/settingsSearchIndex";
import {
  INVENTORY_ORDERS,
  PURCHASING,
  CATALOG_POLICY,
  PRICING_POLICY,
  STAFF_POLICY,
} from "@/pages/settings/redesign/registryClusters";

const ARABIC = /[\u0600-\u06FF]/;

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...args) => apiMock(...args) }));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { tenants: [{ id: "tenant-1", name: "Nour Boutique", slug: "nour", role_code: "owner", currency: "EGP" }] },
    refreshUser: vi.fn(async () => ({})),
  }),
  useOptionalAuth: () => ({
    user: { tenants: [{ id: "tenant-1", name: "Nour Boutique", slug: "nour", role_code: "owner", currency: "EGP" }] },
  }),
}));

import ShopSettings from "@/pages/settings/redesign/ShopSettings";
import ReturnsSettings from "@/pages/settings/redesign/ReturnsSettings";

afterEach(() => {
  cleanup();
  apiMock.mockClear();
  localStorage.clear();
});

/** Arabic outside comments and t(key, "fallback") / _fallback lines. */
function hardcodedArabic(relPath) {
  const src = readFileSync(new URL(relPath, import.meta.url), "utf8");
  const hits = [];
  let inBlock = false;
  src.split("\n").forEach((line, i) => {
    const s = line.trim();
    if (inBlock) {
      if (s.includes("*/")) inBlock = false;
      return;
    }
    if (s.startsWith("/*") && !s.includes("*/")) { inBlock = true; return; }
    if (s.startsWith("//") || s.startsWith("*")) return;
    if (!ARABIC.test(line)) return;
    if (/\bt\("[^"]+",/.test(line) || line.includes("_fallback")) return;
    // Bilingual pairs chosen by lang/isAr on the same or previous line are
    // the established pattern in the older surfaces; the converted pages
    // below must have none at all, so no exception is granted here.
    hits.push(`${relPath}:${i + 1}: ${s.slice(0, 120)}`);
  });
  return hits;
}

describe("converted settings surfaces carry no hardcoded Arabic UI", () => {
  const files = [
    "../../pages/settings/redesign/ShopSettings.jsx",
    "../../pages/settings/redesign/ReturnsSettings.jsx",
    "../../pages/settings/redesign/StaffSettings.jsx",
    "../../pages/settings/redesign/ReceiptSettings.jsx",
    "../../pages/settings/redesign/BranchSettings.jsx",
    "../../pages/settings/redesign/RedesignRows.jsx",
    "../../pages/settings/redesign/V2Sections.jsx",
    "../../pages/settings/redesign/WeekHoursEditor.jsx",
    "../../components/settings/redesign/SettingsSearch.jsx",
  ];
  it("no Arabic literals outside comments/fallbacks", () => {
    expect(files.flatMap(hardcodedArabic)).toEqual([]);
  });
});

describe("dynamic dictionary keys exist in both languages", () => {
  it("registry cluster label/helper/unit/option keys", () => {
    const fields = [...INVENTORY_ORDERS, ...PURCHASING, ...CATALOG_POLICY, ...PRICING_POLICY, ...STAFF_POLICY];
    expect(fields.length).toBeGreaterThan(30);
    for (const f of fields) {
      for (const key of [f.labelKey, f.helperKey, f.unitKey, ...(f.options || []).map((o) => o.labelKey)]) {
        if (!key) continue;
        expect(ar[key], key).toBeTruthy();
        expect(en[key], key).toBeTruthy();
        expect(en[key], key).not.toMatch(ARABIC);
      }
    }
  });

  it("settings search label/helper/breadcrumb keys", () => {
    expect(settingsSearchEntries.length).toBeGreaterThan(80);
    for (const entry of settingsSearchEntries) {
      for (const key of [entry.labelKey, entry.helperKey, entry.breadcrumbKey]) {
        expect(key, entry.id).toBeTruthy();
        expect(ar[key], key).toBeTruthy();
        expect(en[key], key).toBeTruthy();
        expect(en[key], key).not.toMatch(ARABIC);
      }
    }
  });

  it("rd.shop/rd.returns English has no Arabic", () => {
    for (const key of Object.keys(en)) {
      if (key.startsWith("rd.shop.") || key.startsWith("rd.returns.") || key.startsWith("rd.staff.") || key.startsWith("rd.receipt.") || key.startsWith("rd.branch.")) {
        expect(en[key], key).not.toMatch(ARABIC);
        expect(ar[key], key).toBeTruthy();
      }
    }
  });
});

function setupApi() {
  apiMock.mockImplementation(async (path) => {
    if (path.startsWith("/settings/effective")) return {};
    if (path === "/hierarchy/workspaces") return { items: [{ id: "w1", name: "Nour Boutique" }] };
    if (path === "/hierarchy/workspaces/w1/locations") return { items: [] };
    if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
    if (path === "/tenants/tenant-1/timezone") return { timezone: "Africa/Cairo" };
    if (path === "/ai/store-policies") return { items: [] };
    if (path === "/pricing/discount-rules") return [];
    return {};
  });
}

describe("shop + returns render English in English mode", () => {
  it("shop page is English, LTR content, no Arabic chrome", async () => {
    setupApi();
    const { container } = render(
      <I18nProvider forceLang="en">
        <MemoryRouter>
          <ShopSettings />
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(await screen.findByText("Shop & branches")).toBeTruthy();
    expect(await screen.findByLabelText("Shop name")).toBeTruthy();
    // Working hours is its own function page now — the nav link is the door.
    expect(screen.getByRole("link", { name: "Working hours" })).toBeTruthy();
    expect(container.textContent).not.toMatch(ARABIC);
  });

  it("returns page is English, no Arabic chrome", async () => {
    setupApi();
    const { container } = render(
      <I18nProvider forceLang="en">
        <MemoryRouter>
          <ReturnsSettings />
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(await screen.findByText("Returns & discounts")).toBeTruthy();
    expect(screen.getByText("Return reasons")).toBeTruthy();
    expect(screen.queryByText("Loyalty points")).toBeNull();
    expect(container.textContent).not.toMatch(ARABIC);
  });
});

describe("dashboard currency follows the UI language on first render", () => {
  it("provider syncs data-lang before a child formats money", () => {
    localStorage.setItem("salesos.lang", "en");
    document.documentElement.setAttribute("lang", "ar"); // index.html hardcode
    document.documentElement.removeAttribute("data-lang");
    let seen = "";
    function Child() {
      seen = `${formatCurrency(0)}|${formatCurrency(0, false, "USD")}`;
      return null;
    }
    render(
      <I18nProvider>
        <Child />
      </I18nProvider>,
    );
    expect(seen).toContain("EGP\u00A00");
    expect(seen).not.toMatch(ARABIC);
    expect(document.title).toBe("FIHRIST | Sales Operating System for Stores");
  });
});
