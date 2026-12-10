// @vitest-environment jsdom
/**
 * Settings density regression guard.
 *
 * HAMED live-checked /settings/shop on a wide monitor (2026-12-08) and rejected
 * the empty half-screen: the form was capped at 720px, inputs were fixed at
 * 210px opposite their labels, and single-line rows were taller than the
 * control. These tests pin the wide-screen treatment (full content width,
 * two-column groups, fluid controls, compact 48px rows) so a future max-width
 * cannot quietly bring the emptiness back. jsdom does no layout, so geometry
 * is asserted through the rendered classes + a source scan; the live device
 * remains the visual verdict.
 */
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test } from "vitest";
import { DenseGroup, DenseRow, DrillRow, RedesignPage, RowSelect, RowStepper, RowText } from "./RedesignRows";

const here = dirname(fileURLToPath(import.meta.url));
const read = (...parts) => readFileSync(join(here, ...parts), "utf8");

describe("RedesignPage density", () => {
  test("uses the full content width and two group columns on wide screens", () => {
    const html = renderToString(
      <RedesignPage title="المحل والفروع" sub="بيانات المحل">
        <DenseGroup title="بيانات المحل">
          <RowText label="اسم المحل" controlId="shop-name" value="" onChange={() => {}} />
        </DenseGroup>
        <DenseGroup title="ساعات العمل">
          <p>ساعات</p>
        </DenseGroup>
      </RedesignPage>,
    );
    expect(html).not.toContain("max-w-[720px]");
    expect(html).toContain("rs-page");
    expect(html).toContain("rs-page-groups");
  });

  test("single-line rows are compact ~46px (v2 prototype)", () => {
    const html = renderToString(
      <MemoryRouter>
        <DenseRow label="اسم المحل" controlId="x">
          <input id="x" />
        </DenseRow>
        <DrillRow label="الفرع" value="الرئيسي" to="/settings/shop" />
      </MemoryRouter>,
    );
    expect(html).toContain("rs-dense-row");
    expect(html).not.toContain("min-h-[56px]");
    expect(html).not.toContain("py-3");
  });

  test("text and select controls are fluid, never stranded at 210px", () => {
    const html = renderToString(
      <>
        <RowText label="اسم المحل" controlId="shop-name" value="" onChange={() => {}} />
        <RowSelect
          label="العملة"
          controlId="shop-currency"
          value="EGP"
          onChange={() => {}}
          options={[{ value: "EGP", label: "جنيه مصري" }]}
        />
      </>,
    );
    expect(html).not.toContain("w-[210px]");
    expect(html).toContain("rs-dense-control-wide");
    expect(html).toContain("w-full");
  });
});

describe("settings density source guard", () => {
  test("no redesign surface reintroduces the narrow caps", () => {
    const files = [
      ["RedesignRows.jsx", read("RedesignRows.jsx")],
      ["SettingsRedesignLayout.jsx", read("../../../components/settings/redesign/SettingsRedesignLayout.jsx")],
      ["SettingsShell.jsx", read("../../../components/settings/SettingsShell.jsx")],
      ["redesign.css", read("../../../components/settings/redesign/redesign.css")],
      ["tokens.css", read("../../../components/settings/ui/tokens.css")],
      ...readdirSync(here)
        .filter((name) => name.endsWith(".jsx") && !name.endsWith(".test.jsx"))
        .map((name) => [name, read(name)]),
    ];
    const banned = ["max-w-[720px]", "max-w-[1060px]", "w-[210px]", "--st-content-max: 1200px"];
    for (const [name, source] of files) {
      for (const needle of banned) {
        expect(source, `${name} must not contain ${needle}`).not.toContain(needle);
      }
    }
  });

  test("v2 CSS: one rail+card system, no stretched multi-column groups", () => {
    const css = read("../../../components/settings/redesign/redesign.css");
    expect(css).toContain(".rs-page-groups");
    expect(css).toMatch(/\.rs-section-rail\s*\{[^}]*grid-template-columns:\s*180px/);
    expect(css).toContain("align-items: start");
    expect(css).toMatch(/\.rs-row, \.rs-dense-row\s*\{[^}]*min-height:\s*46px/);
    expect(css).not.toContain("max-width: 1060px");
  });
});

describe("settings live defects (2026-12-10)", () => {
  test("stepper is LTR so minus is left and plus is right in Arabic too", () => {
    const html = renderToString(<RowStepper label="أيام" value={3} onChange={() => {}} controlId="d" />);
    expect(html).toContain('dir="ltr"');
    expect(html.indexOf("−")).toBeLessThan(html.indexOf("+"));
  });
  test("shop profile promises no brand colour and fields carry format examples", () => {
    const shop = read("ShopSettings.jsx");
    for (const k of ["phone","email","address","city","postal","website"]) expect(shop).toContain(`rd.shop.${k}Placeholder`);
    const ar = read("../../../lib/i18n/ar.js");
    expect(ar).not.toContain("والعملة ولون العلامة");
  });
  test("policy save cannot wipe text when load fails or nothing changed", () => {
    for (const f of ["ReturnsSettings.jsx","V2Sections.jsx"]) {
      const src = read(f);
      expect(src, f).toContain("draft === original");
      expect(src, f).not.toContain("catch(() => alive && setLoaded(true))");
    }
  });
});
