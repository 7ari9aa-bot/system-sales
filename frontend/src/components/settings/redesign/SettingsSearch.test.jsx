/**
 * Settings search UI — failing-first.
 *
 * A search field at the top of settings on every screen, placeholder
 * "ابحث في الإعدادات…". Each result shows label + one-line
 * "what this does" + breadcrumb and jumps STRAIGHT to the control (route + controlId
 * anchor + highlight), not to a category page. "No results" shows the 3 closest
 * settings + a support link, never a dead end. Search works on entries passed as a prop
 * so it is testable without the sibling fragments.
 *
 * Vitest runs in node (no DOM), so interaction is covered at the pure-function level
 * (selectSearchEntry / queue + apply highlight) and rendering at the static level
 * (initialQuery drives the visible results).
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import SettingsSearch, {
  filterSearchEntriesByAccess,
  selectSearchEntry,
  queueSearchHighlight,
  applySearchHighlight,
  consumePendingSearchHighlight,
  SEARCH_HIGHLIGHT_KEY,
} from "./SettingsSearch";
import { settingsSearchEntries } from "./settingsSearchIndex";
import { canSeeSection } from "@/lib/settingsAccess";

const ENTRIES = [
  {
    id: "receipt-tax",
    label: "الفاتورة والضريبة",
    helper: "ماذا يظهر في الفاتورة، ونسبة الضريبة",
    synonyms: ["ضريبة", "tax", "فاتورة"],
    route: "/settings/receipt",
    controlId: "tax-rate",
    breadcrumb: "الإعدادات / الفاتورة والضريبة",
  },
  {
    id: "staff-pin",
    label: "الموظفون",
    helper: "الرقم السري للكاشير",
    synonyms: ["كاشير", "PIN"],
    route: "/settings/staff",
    controlId: "cashier-pin",
    breadcrumb: "الإعدادات / الموظفون",
  },
];

const renderSearch = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={["/settings/shop"]}>
        <SettingsSearch entries={ENTRIES} {...props} />
      </MemoryRouter>
    </I18nProvider>,
  );

describe("SettingsSearch rendering", () => {
  test("placeholder is the brief's plain-words prompt", () => {
    const html = renderSearch();
    expect(html).toContain("ابحث في الإعدادات…");
    expect(html).toContain('type="search"');
  });

  test("typing a query shows label + helper + breadcrumb for each hit", () => {
    const html = renderSearch({ initialQuery: "الضريبة" });
    expect(html).toContain("الفاتورة والضريبة");
    expect(html).toContain("ماذا يظهر في الفاتورة، ونسبة الضريبة");
    expect(html).toContain("الإعدادات / الفاتورة والضريبة");
    expect(html).not.toContain("الموظفون");
  });

  test("an unknown query shows no-results: 3 closest settings + a support link", () => {
    const html = renderSearch({ initialQuery: "zzzqqq", entries: settingsSearchEntries });
    expect(html).toContain("لا توجد نتائج مطابقة");
    // Exactly the 3 closest, each a real setting link.
    expect((html.match(/data-closest="true"/g) || []).length).toBe(3);
    expect(html).toContain("تواصل مع الدعم");
    expect(html).toContain("mailto:support@fihrist.world");
  });

  test("no query means no results panel at all", () => {
    const html = renderSearch();
    expect(html).not.toContain("لا توجد نتائج مطابقة");
    expect(html).not.toContain("data-closest");
  });
});

describe("filterSearchEntriesByAccess", () => {
  test("search never offers a page the guard will deny", () => {
    const cashier = { roleCode: "cashier", permissions: new Set() };
    const routes = filterSearchEntriesByAccess(settingsSearchEntries, (section) =>
      canSeeSection(cashier, section),
    ).map((entry) => entry.route);
    expect(routes).toContain("/settings/security/password");
    expect(routes).toContain("/settings/notifications/sounds");
    expect(routes).not.toContain("/settings/security/policies");
    expect(routes).not.toContain("/settings/security/screen-lock");
    expect(routes).not.toContain("/settings/security/privacy");
    expect(routes).not.toContain("/settings/channels");
    expect(routes).not.toContain("/settings/notifications/events");
  });

  test("unknown access is not a denial", () => {
    const entries = [{ id: "x", route: "/settings/channels" }];
    expect(filterSearchEntriesByAccess(entries, () => null)).toEqual(entries);
  });
});

describe("selectSearchEntry", () => {
  test("navigates to the entry route and queues the control highlight", () => {
    const navigate = vi.fn();
    const store = new Map();
    const sessionStorageStub = {
      setItem: (k, v) => store.set(k, v),
      getItem: (k) => store.get(k) ?? null,
      removeItem: (k) => store.delete(k),
    };
    selectSearchEntry(ENTRIES[0], {
      navigate,
      pathname: "/settings/shop",
      sessionStorage: sessionStorageStub,
    });
    expect(navigate).toHaveBeenCalledWith("/settings/receipt");
    expect(store.get(SEARCH_HIGHLIGHT_KEY)).toBe("tax-rate");
  });

  test("already on the route: no navigation, highlights immediately (queueing alone never fired)", () => {
    const navigate = vi.fn();
    const store = new Map();
    const sessionStorageStub = {
      setItem: (k, v) => store.set(k, v),
      getItem: (k) => store.get(k) ?? null,
      removeItem: (k) => store.delete(k),
    };
    selectSearchEntry(ENTRIES[0], {
      navigate,
      pathname: "/settings/receipt",
      sessionStorage: sessionStorageStub,
    });
    expect(navigate).not.toHaveBeenCalled();
    // No queue: the layout consumes on pathname change, which never
    // happens here — the highlight starts in place instead.
    expect(store.has(SEARCH_HIGHLIGHT_KEY)).toBe(false);
  });

  test("an entry with no controlId navigates without queuing a highlight", () => {
    const navigate = vi.fn();
    const store = new Map();
    const sessionStorageStub = {
      setItem: (k, v) => store.set(k, v),
      getItem: (k) => store.get(k) ?? null,
      removeItem: (k) => store.delete(k),
    };
    selectSearchEntry(
      { ...ENTRIES[0], controlId: null },
      { navigate, pathname: "/settings/shop", sessionStorage: sessionStorageStub },
    );
    expect(navigate).toHaveBeenCalledWith("/settings/receipt");
    expect(store.has(SEARCH_HIGHLIGHT_KEY)).toBe(false);
  });
});

describe("search highlight plumbing", () => {
  test("queue + consume round-trips the control id and clears the key", async () => {
    const store = new Map();
    const sessionStorageStub = {
      setItem: (k, v) => store.set(k, v),
      getItem: (k) => store.get(k) ?? null,
      removeItem: (k) => store.delete(k),
    };
    queueSearchHighlight("tax-rate", sessionStorageStub);
    expect(store.get(SEARCH_HIGHLIGHT_KEY)).toBe("tax-rate");
    // consume applies the highlight (no document in node — resolves
    // false) and clears. With a document it waits for the control to
    // render before clearing (settingsShellQuality.test.jsx).
    await expect(consumePendingSearchHighlight(sessionStorageStub)).resolves.toBe(false);
    expect(store.has(SEARCH_HIGHLIGHT_KEY)).toBe(false);
  });

  test("applySearchHighlight is a no-op without a document", () => {
    expect(applySearchHighlight("tax-rate")).toBe(false);
  });
});
