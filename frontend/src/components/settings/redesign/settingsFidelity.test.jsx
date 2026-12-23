/**
 * Settings fidelity round 4 guards — prototype tsmym-l-ddt-ljdyd values,
 * exact. Rounds 1-3 pinned self-chosen thresholds (grey sidebar, 340px
 * header search, 200px rail, two-column row flow, 96px voice gutter)
 * and passed while production differed from the prototype. These guards
 * pin the prototype's own numbers; e2e/settings-fidelity.spec.js
 * measures the rendered pages at 1536/1228/1920/390.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (rel) => fs.readFileSync(path.join(here, rel), "utf-8");
const css = () => read("redesign.css");

describe("settings fidelity round 4 (prototype exact)", () => {
  test("tokens map onto ds (teal identity), geometry stays prototype", () => {
    const tokens = read("../ui/tokens.css");
    for (const value of [
      "--st-bg: var(--ds-canvas)", "--st-surface: var(--ds-surface)",
      "--st-sidebar-bg: var(--ds-surface)",
      "--st-border: var(--ds-line)", "--st-border-strong: var(--ds-line-strong)",
      "--st-text: var(--ds-ink)", "--st-text-muted: var(--ds-ink-muted)",
      "--st-accent: var(--ds-action)", "--st-accent-dark: var(--ds-action-hover)",
      "--st-accent-soft: var(--ds-action-soft)",
      "--st-danger: var(--ds-danger)", "--st-warning: var(--ds-warning)",
      "--primary: 174 62% 26%",
      "--sidebar-background: 0 0% 100%",
      '"IBM Plex Sans Arabic"',
    ]) expect(tokens).toContain(value);
    // No second hex palette: dark flips through the ds vars.
    expect(tokens).not.toMatch(/--st-[\w-]+:\s*#/);
    expect(tokens).toMatch(/font-size:\s*14\.5px/);
    const layout = read("SettingsRedesignLayout.jsx");
    expect(layout).not.toContain("data-dashboard-theme-scope");
  });

  test("shell: 248 white sidebar left, search inside it, no header/drawer; voice gutter at lg", () => {
    expect(css()).toMatch(/\.rs-settings-sidebar\s*\{[^}]*order:\s*1;[^}]*width:\s*248px;[^}]*flex:\s*0 0 248px/);
    expect(css()).toMatch(/\.rs-sidebar-inner\s*\{[^}]*padding:\s*16px 12px 18px;[^}]*gap:\s*2px/);
    expect(css()).toMatch(/\.rs-search-wrap \.rs-search-input\s*\{[^}]*height:\s*38px;[^}]*background:\s*var\(--st-bg/);
    expect(css()).toMatch(/\.rs-settings-mainwrap\s*\{[^}]*padding:\s*20px/);
    // Live review 2026-12-15 (HAMED approved): the fixed voice circle
    // covered content while scrolling, so the physical-right SAFE_GUTTER
    // strip is reserved at lg again — round 4's no-gutter rule is retired.
    expect(css()).toContain("padding-right: 96px");
    expect(css()).not.toContain("padding-bottom: 144px");
    // Search results (420px) float over content: the sidebar must not be
    // the scroll container or overflow clipping cuts Arabic titles.
    expect(css()).toMatch(/\.rs-settings-sidebar\s*\{[^}]*overflow:\s*visible/);
    expect(css()).toMatch(/\.rs-sidebar-nav\s*\{[^}]*overflow-y:\s*auto/);
    expect(css()).toMatch(/\.rs-search-results\s*\{[^}]*max-height:\s*min\(60vh, 520px\)/);
    const layout = read("SettingsRedesignLayout.jsx");
    expect(layout).not.toContain("rs-settings-header");
    expect(layout).not.toContain("hamburger");
    expect(layout).toContain("search={");
    const sidebar = read("SettingsRedesignSidebar.jsx");
    expect(sidebar).toContain("rs-side-foot");
    expect(sidebar).not.toContain("rs-sidebar-label");
    expect(sidebar).not.toContain("ChevronLeft");
    // Advanced sub-items carry no icons; كل الإعدادات/سجل النشاط left the nav.
    expect(sidebar).not.toContain('labelKey: "settings.redesign.nav.all"');
    expect(sidebar).not.toMatch(/advancedEinvoice.*icon/);
  });

  test("nav, page head, rail, card, rows at prototype values", () => {
    expect(css()).toMatch(/\.rs-nav-item, \.rs-adv-toggle\s*\{[^}]*padding:\s*7px 10px;[^}]*font-size:\s*14px;[^}]*min-height:\s*38px/);
    expect(css()).toMatch(/\.rs-adv-items\s*\{[^}]*padding-inline-start:\s*14px/);
    expect(css()).toMatch(/\.rs-adv-item\s*\{[^}]*font-size:\s*13\.5px;[^}]*min-height:\s*34px/);
    expect(css()).toMatch(/\.rs-page-head h1[^{]*\{[^}]*font-size:\s*22px;[^}]*font-weight:\s*700/);
    expect(css()).toMatch(/\.rs-section-rail\s*\{[^}]*gap:\s*16px;[^}]*grid-template-columns:\s*180px minmax\(0, 1fr\)/);
    expect(css()).toMatch(/\.rs-section-rail-title\s*\{[^}]*font-size:\s*15px;[^}]*font-weight:\s*600/);
    expect(css()).toMatch(/\.rs-section-card, \.rs-group\s*\{[^}]*border-radius:\s*12px;[^}]*box-shadow:\s*var\(--st-shadow-card\)/);
    expect(css()).toMatch(/\.rs-row, \.rs-dense-row\s*\{[^}]*padding:\s*9px 16px;[^}]*min-height:\s*46px/);
    expect(css()).toMatch(/\.rs-row-label-text[^{]*\{[^}]*font-weight:\s*500;[^}]*font-size:\s*14px/);
    // No two-column row flow, no container queries, no class-substring rules.
    expect(css()).not.toContain("@container");
    expect(css()).not.toContain('[class*=');
    expect(css()).not.toContain("container-type");
  });

  test("toggle 44x25 with state word; inputs 40/36; buttons 38", () => {
    expect(css()).toMatch(/\.rs-switch input[^{]*\{[^}]*width:\s*44px;[^}]*height:\s*25px/);
    expect(css()).toMatch(/\.rs-state-txt\s*\{[^}]*font-size:\s*12px;[^}]*font-weight:\s*600;[^}]*min-width:\s*34px/);
    expect(css()).toMatch(/\.rs-paired-fields input[^{]*\{[^}]*height:\s*40px/);
    expect(css()).toMatch(/\.rs-section-card input[^{]*\{[^}]*height:\s*36px/);
    expect(css()).toMatch(/\.rs-btn\s*\{[^}]*height:\s*38px;[^}]*font-size:\s*13\.5px/);
    for (const rel of [
      "../../../pages/settings/redesign/RedesignRows.jsx",
      "SettingsRow.jsx",
      "../agents/AgentSection.jsx",
      "../ui/SettingsToggle.jsx",
    ]) expect(read(rel), rel).toContain("rs-state-txt");
  });

  test("folded is the in-card prototype panel, margin 153, no hint text", () => {
    expect(css()).toMatch(/\.rs-folded-section\s*\{[^}]*margin-inline-start:\s*153px/);
    expect(css()).toMatch(/\.rs-folded-body\s*\{[^}]*background:\s*var\(--st-bg/);
    expect(css()).toMatch(/\.rs-fold-title\s*\{[^}]*font-size:\s*13\.5px;[^}]*font-weight:\s*600/);
    for (const rel of ["SettingsPrimitives.jsx", "../../../pages/settings/redesign/V2Sections.jsx", "../agents/AdvancedSection.jsx"]) {
      const source = read(rel);
      expect(source, rel).toContain("rs-folded-section");
      expect(source, rel).not.toContain("settings.folded.hint");
      expect(source.match(/rs-fold-title/g)?.length, rel).toBe(1);
    }
  });

  test("receipt: 1fr + 322 sticky preview, rail above card, paper capped 322", () => {
    expect(css()).toMatch(/\.rs-receipt-grid\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\) 322px;[^}]*gap:\s*16px/);
    expect(css()).toMatch(/\.rs-receipt-groups \.rs-section-rail\s*\{[^}]*display:\s*block/);
    expect(css()).toMatch(/\.rs-preview-sticky\s*\{[^}]*position:\s*sticky;[^}]*top:\s*20px/);
    expect(css()).toMatch(/\.rs-receipt-paper\s*\{[^}]*padding:\s*18px 18px 14px;[^}]*max-width:\s*322px/);
    const receipt = read("../../../pages/settings/redesign/ReceiptSettings.jsx");
    expect(receipt).not.toContain("xl:grid-cols");
    expect(receipt).not.toContain("max-w-[420px]");
  });

  test("agent is one stacked page, both groups, no tabs", () => {
    const agent = read("../../../pages/settings/AgentSettings.jsx");
    expect(agent).toContain("agent-group-");
    expect(agent).not.toContain("aria-pressed={tab");
    expect(agent).not.toContain("Sparkles");
    expect(agent).toContain("#customer-agent");
    expect(css()).not.toMatch(/\.rs-agent-fields\s*\{[^}]*grid-template-columns:\s*repeat\(2/);
  });

  test("channels rows + folded panels; notifications sound single column", () => {
    const channels = read("../../../pages/settings/redesign/ChannelsSettings.jsx");
    expect(channels).toContain("rs-chan-ic");
    expect(channels).toContain("rs-channel-panel");
    expect(channels).toContain('variant="quiet"');
    expect(channels).not.toContain("max-w-[560px]");
    const picker = read("../../../pages/settings/redesign/NotificationSoundPicker.jsx");
    expect(picker).not.toContain("xl:grid-cols-3");
    expect(picker).toContain("IconButton"); // ds play button (batch C), was rs-play-btn
    expect(picker).toContain("<DsSelect"); // ds select (batch C), was raw <select>
  });

  test("one 920 breakpoint: top-block sidebar, rail stack, preview first", () => {
    expect(css()).toMatch(/@media \(max-width: 920px\)/);
    expect(css()).not.toMatch(/@media \(max-width: (860|760|1024)px\)/);
    const mobile = css().slice(css().indexOf("@media (max-width: 920px)"));
    expect(mobile).toContain("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)");
    expect(mobile).toMatch(/\.rs-preview-sticky\s*\{[^}]*order:\s*-1/);
    expect(mobile).toMatch(/\.rs-settings-mainwrap\s*\{[^}]*padding:\s*20px/);
  });

  test("autosave feedback is the bottom toast; no dead brand-colour control", () => {
    expect(css()).toMatch(/\.rs-save-feedback\s*\{[^}]*bottom:\s*calc\(24px/);
    expect(css()).toMatch(/\.rs-save-feedback\s*\{[^}]*background:\s*var\(--ds-ink\)/);
    const shop = read("../../../pages/settings/redesign/ShopSettings.jsx");
    expect(shop).not.toContain('id="shop-brand-color"');
    expect(shop).toContain("PairedFields");
  });

  test("channels, notifications and agent sections use the rail system", () => {
    for (const rel of [
      "../../../pages/settings/redesign/ChannelsSettings.jsx",
      "../../../pages/settings/redesign/NotificationsSettings.jsx",
      "../agents/AgentSection.jsx",
    ]) {
      expect(read(rel), rel).toMatch(/SectionRail|rs-section-rail/);
    }
  });
});
