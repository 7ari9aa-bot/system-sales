/**
 * Settings v2 fidelity guards (HAMED live verdict on PR #184, 2026-12-08).
 *
 * The first v2 build passed 5303 tests while production did not match the
 * approved prototype: warm beige sidebar/inputs, a giant search bar, a
 * double section rail, and receipt cards squeezed to 163px. Those tests
 * asserted token strings and class names, never rendered geometry or
 * colours. These guards pin the root causes; e2e/settings-fidelity.spec.js
 * measures the rendered pages at real viewport widths.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (rel) => fs.readFileSync(path.join(here, rel), "utf-8");

describe("settings fidelity root-cause guards", () => {
  test("settings theme is neutral including sidebar and inputs, not warm dashboard", () => {
    const tokens = read("../ui/tokens.css");
    expect(tokens).toContain(":root:has([data-settings-ui])");
    expect(tokens).toMatch(/--sidebar-background:\s*240 5% 96%/);
    expect(tokens).toMatch(/--background:\s*0 0% 100%/);
    expect(tokens).toMatch(/--surface:\s*240 5% 95%/);
    const layout = read("SettingsRedesignLayout.jsx");
    expect(layout).not.toContain("data-dashboard-theme-scope");
  });

  test("search is compact, never a full-width bar", () => {
    const css = read("redesign.css");
    expect(css).toMatch(/\.rs-search-shell\s*\{[^}]*width:\s*min\(340px, 100%\)/);
    const layout = read("SettingsRedesignLayout.jsx");
    expect(layout).toContain("rs-search-shell");
    expect(layout).not.toMatch(/min-w-0 flex-1">\s*<SettingsSearch/);
  });

  test("one rail system: no second page-nav rail in front of section rails", () => {
    const v2 = read("../../../pages/settings/redesign/V2Sections.jsx");
    expect(v2).not.toContain("v2-rail");
    expect(v2).not.toContain("v2-layout");
    const agent = read("../../../pages/settings/AgentSettings.jsx");
    expect(agent).not.toContain("agent-section-rail");
    expect(agent).not.toContain("lg:grid-cols-[150px_minmax(0,1fr)]");
  });

  test("receipt options never squeeze into viewport-based columns", () => {
    const css = read("redesign.css");
    expect(css).toMatch(/\.rs-receipt-groups\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/);
    expect(css).not.toMatch(/rs-receipt-groups[^}]*repeat\(2/);
  });

  test("rows put the control in the adjacent bounded column", () => {
    const rows = read("../../../pages/settings/redesign/RedesignRows.jsx");
    expect(rows).toContain("rs-dense-row");
    expect(rows).toContain("sm:grid-cols-[minmax(170px,280px)_minmax(0,400px)]");
    const shell = read("../SettingsShell.jsx");
    expect(shell).toContain("rs-dense-row");
  });

  test("round 2: wide cards fill with two row columns, folded rows are real", () => {
    const css = read("redesign.css");
    expect(css).toContain("container-type: inline-size");
    expect(css).toMatch(/@container \(min-width: 840px\)/);
    expect(css).toContain(".rs-fold-header");
    expect(css).not.toMatch(/\.rs-fold-closed \{[^}]*dashed/);
    const prim = read("SettingsPrimitives.jsx");
    expect(prim).toContain("rs-fold-header");
    expect(prim).not.toContain('aria-hidden="true" />');
    const sidebar = read("SettingsRedesignSidebar.jsx");
    expect(sidebar).toContain("w-[228px]");
    expect(sidebar).toContain("overflow-y-auto");
  });

  test("round 3: folded title once, nested grids cannot overlap, circle gutter real", () => {
    const css = read("redesign.css");
    // Folded header inside one card, title once. Round 4: the hint +
    // chevron sit at the row end (drill-row grammar) with the
    // description filling the middle — never an empty left half.
    expect(css).toMatch(/\.rs-fold-header\s*\{[^}]*display:\s*flex/);
    expect(css).toMatch(/\.rs-folded-section\s*\{[^}]*margin-inline-start:\s*220px/);
    expect(css).toContain(".rs-folded-section + .rs-folded-section");
    for (const rel of ["SettingsPrimitives.jsx", "../../../pages/settings/redesign/V2Sections.jsx", "../agents/AdvancedSection.jsx"]) {
      const source = read(rel);
      expect(source, rel).toContain("rs-folded-section");
      expect(source, rel).not.toContain("rs-fold-closed-row");
      // Title rendered once in the folded component (one {title} in header).
      expect(source.match(/rs-fold-title/g)?.length, rel).toBe(1);
    }
    // Agent fieldset spans the card; controls wrap inside two-column cells.
    expect(css).toContain(".rs-agent-fields > fieldset");
    expect(css).toMatch(/\.rs-card-inner \.rs-dense-row \.flex\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toContain('max-width: none');
    // Voice-circle gutter reserves the full circle strip at scaled widths.
    expect(css).toMatch(/padding-inline-start:\s*88px/);
    const field = read("../SettingField.jsx");
    expect(field).toContain("flex flex-wrap items-center gap-2");
    const agent = read("../agents/AgentSection.jsx");
    expect(agent).not.toContain("minmax(180px");
  });

  test("round 4: agent fields one column, hand-built rule cannot squeeze labels", () => {
    const css = read("redesign.css");
    // Agent fields stack label+control rows; a section's own two-column
    // grid is the only second level (label-above inside it).
    expect(css).toMatch(/\.rs-agent-fields\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/);
    expect(css).toContain(".rs-agent-fields fieldset .rs-agent-field");
    // The hand-built-row override excludes agent fields and bounds the
    // control column, so a segmented control can never collapse a label
    // to word-per-line again.
    expect(css).toContain(':not(.rs-agent-field)');
    expect(css).toMatch(/grid-template-columns:\s*minmax\(160px, 1fr\) minmax\(0, 420px\)/);
    // Rail wide enough that titles/descriptions do not wrap per word.
    expect(css).toMatch(/\.rs-section-rail\s*\{[^}]*grid-template-columns:\s*200px/);
    // Folded hint is translated, never hardcoded Arabic in English mode.
    for (const rel of ["SettingsPrimitives.jsx", "../../../pages/settings/redesign/V2Sections.jsx", "../agents/AdvancedSection.jsx"]) {
      expect(read(rel), rel).toContain("settings.folded.hint");
    }
  });

  test("brand colour is a colour picker, not a raw hex text row", () => {
    const shop = read("../../../pages/settings/redesign/ShopSettings.jsx");
    expect(shop).toContain('id="shop-brand-color"');
    expect(shop).toContain('type="color"');
    expect(shop).toContain("PairedFields");
  });

  test("channels, notifications and agent sections use the rail system", () => {
    for (const rel of [
      "../../../pages/settings/redesign/ChannelsSettings.jsx",
      "../../../pages/settings/redesign/NotificationsSettings.jsx",
      "../agents/AgentSection.jsx",
    ]) {
      const source = read(rel);
      expect(source, rel).toMatch(/SectionRail|rs-section-rail/);
    }
  });
});
