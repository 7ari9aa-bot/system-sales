// UX pass part 2, findings 13 + 15: owner-facing copy guards. These pin the
// exact strings the live pass caught (raw English, «الانبوكس», a demo label on
// production, shortcuts landing in general settings, an invented SH- shift
// code) so they cannot creep back in a later edit.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import ar from "./i18n/ar.js";

const src = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

describe("plain-Arabic owner-facing copy", () => {
  it("the AI usage window is not hardcoded English", () => {
    const token = src("../components/dashboard/TokenIndicator.jsx");
    expect(token).not.toContain("AI tokens used");
    expect(token).not.toContain("Spent this cycle");
    expect(token).not.toContain("AI token consumption");
  });

  it("the assistant nav item is Arabic in the Arabic dictionary", () => {
    expect(ar["nav.salesAssistant"]).toMatch(/[؀-ۿ]/);
    expect(ar["nav.salesAssistant"]).not.toContain("Fihrist Agent");
  });

  it("no «الانبوكس» transliteration survives", () => {
    for (const rel of ["../pages/Analytics.jsx", "../components/inbox/ChannelChat.jsx"]) {
      expect(src(rel), rel).not.toContain("الانبوكس");
    }
  });

  it("no demo wording on the production returns screen", () => {
    expect(src("../cashier/components/exchanges/ExchangeInvoiceSearch.jsx")).not.toContain(
      "فواتير جاهزة للتجربة",
    );
  });

  it("keyboard shortcuts open a shortcuts list, not general settings", () => {
    const header = src("../components/dashboard/Header.jsx");
    expect(header).not.toMatch(/id: "shortcuts", to: "\/settings"/);
    expect(header).toContain("shortcutsOpen");
  });

  it("the greeting uses the Arabic comma in Arabic", () => {
    const header = src("../components/dashboard/Header.jsx");
    expect(header).toContain("،");
    expect(header).not.toContain("`${greeting(t)}, ${displayName}`");
  });

  it("a shift is never labelled with an invented SH- code", () => {
    expect(src("../cashier/api/shiftAdapter.js")).not.toContain("SH-");
  });

  it("date filters ask the browser for day-first dates in the UI language", () => {
    for (const rel of [
      "../cashier/components/sales/SalesLogFilters.jsx",
      "../cashier/components/inventory/MovementFilters.jsx",
    ]) {
      expect(src(rel), rel).toContain('lang="ar-EG"');
    }
    // Round 3: the returns log follows the UI language (ar-EG / en-GB,
    // both day-first) instead of forcing Arabic dates in English mode.
    const activity = src("../cashier/components/activity/ActivityLogFilters.jsx");
    expect(activity).toContain('lang === "en" ? "en-GB" : "ar-EG"');
    expect(activity).toContain("lang={dateLang}");
    const returns = src("../cashier/components/returns/ReturnLogFilters.jsx");
    expect(returns).toContain('useOptionalLang() === "en" ? "en-GB" : "ar-EG"');
    expect(returns).toContain("lang={dateLang}");
  });

  it("the model-data heading is not duplicated in the product form", () => {
    const basics = src("../cashier/components/products/ProductBasicsSection.jsx");
    expect(basics).not.toContain(">بيانات الموديل</h2>");
  });
});
