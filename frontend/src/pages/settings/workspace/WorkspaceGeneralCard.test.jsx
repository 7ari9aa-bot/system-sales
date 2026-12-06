/**
 * The workspace general card: the one editor for the workspace-level defaults.
 *
 * What is pinned here is what the screen promises: every one of the four workspace
 * keys has a control, the labels come from the registry definitions the endpoint
 * returns (so a key renamed on the server renames itself here), the fiscal-year
 * picker offers all twelve months, and the currency is shown read-only with a link
 * to the regional card instead of a second editor. The save button starts disabled
 * because an untouched form must not write — writing would bump the revision and
 * fire a settings.changed event for nothing.
 *
 * A closed Radix select renders no options into static markup, so the month list is
 * pinned through the exported `fiscalMonthOptions` helper instead of the DOM.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { WorkspaceGeneralForm, fiscalMonthOptions } from "./WorkspaceGeneralCard";

const defn = (key, labelAr, labelEn, extra = {}) => ({
  key,
  domain: "organization",
  type: "string",
  default: null,
  scopes: ["tenant", "workspace"],
  allowed_values: extra.allowed_values ?? null,
  label_ar: labelAr,
  label_en: labelEn,
  description_ar: extra.description_ar ?? "",
  description_en: extra.description_en ?? "",
});

const RESOLVED = {
  "organization.default_language": {
    key: "organization.default_language",
    value: "ar",
    scope: "workspace",
    is_inherited: false,
    is_default: false,
    definition: defn("organization.default_language", "اللغة الافتراضية", "Default Language", {
      allowed_values: ["ar", "en"],
    }),
  },
  "organization.brand_color": {
    key: "organization.brand_color",
    value: "#2563EB",
    scope: "workspace",
    is_inherited: false,
    is_default: false,
    definition: defn("organization.brand_color", "لون العلامة التجارية", "Brand Color"),
  },
  "organization.fiscal_year_start_month": {
    key: "organization.fiscal_year_start_month",
    value: 1,
    scope: "workspace",
    is_inherited: false,
    is_default: false,
    definition: defn(
      "organization.fiscal_year_start_month",
      "بداية السنة المالية (شهر)",
      "Fiscal Year Start Month",
    ),
  },
  "business.vertical": {
    key: "business.vertical",
    value: "apparel",
    scope: "workspace",
    is_inherited: false,
    is_default: false,
    definition: defn("business.vertical", "قطاع النشاط", "Industry", {
      allowed_values: ["general", "apparel", "pharmacy", "restaurant"],
    }),
  },
};

const render = (resolved = RESOLVED, { lang = "en", currency = "EGP" } = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang={lang}>
      <WorkspaceGeneralForm resolved={resolved} currency={currency} />
    </I18nProvider>,
  );

describe("WorkspaceGeneralForm", () => {
  test("renders a control for every workspace key, labelled from its definition", () => {
    const html = render();
    for (const testid of [
      "workspace-default-language",
      "workspace-brand-color-picker",
      "workspace-brand-color",
      "workspace-fiscal-year",
      "workspace-vertical",
      "workspace-general-save",
    ]) {
      expect(html).toContain(`data-testid="${testid}"`);
    }
    expect(html).toContain("Default Language");
    expect(html).toContain("Brand Color");
    expect(html).toContain("Fiscal Year Start Month");
    expect(html).toContain("Industry");
    // the saved brand colour is the picker's value, not the fallback
    expect(html).toContain('value="#2563EB"');
  });

  test("labels the same rows in Arabic", () => {
    const html = render(RESOLVED, { lang: "ar" });
    expect(html).toContain("اللغة الافتراضية");
    expect(html).toContain("لون العلامة التجارية");
    expect(html).toContain("بداية السنة المالية (شهر)");
    expect(html).toContain("قطاع النشاط");
  });

  test("shows the currency read-only, linked to the regional card", () => {
    const html = render();
    expect(html).toContain("EGP");
    expect(html).toContain('href="#workspace-regional"');
    // no input edits the currency on this card
    expect(html).not.toContain('data-testid="workspace-currency"');
  });

  test("starts with save disabled: an untouched form must not write", () => {
    const html = render();
    const save = html.match(/<button[^>]*data-testid="workspace-general-save"[^>]*>/);
    expect(save).not.toBeNull();
    expect(save[0]).toContain("disabled");
  });

  test("marks a default value as the default, not as a workspace choice", () => {
    const inherited = {
      ...RESOLVED,
      "business.vertical": { ...RESOLVED["business.vertical"], value: "general", is_default: true },
    };
    expect(render(inherited)).toContain("Default value");
    expect(render()).toContain("Set at workspace level");
  });
});

describe("fiscalMonthOptions", () => {
  test("offers all twelve months, January first, each named", () => {
    const options = fiscalMonthOptions(false);
    expect(options).toHaveLength(12);
    expect(options[0]).toEqual({ value: "1", label: "January" });
    expect(options[11]).toEqual({ value: "12", label: "December" });
    expect(new Set(options.map((option) => option.label)).size).toBe(12);
    const ar = fiscalMonthOptions(true);
    expect(ar).toHaveLength(12);
    expect(new Set(ar.map((option) => option.label)).size).toBe(12);
  });
});
