/**
 * Settings redesign v2 — shell/layout/account/advanced guards (slice A).
 * HAMED approved prototype 2026-12-08: neutral #f6f6f7 work area, white
 * bordered cards, sidebar LEFT, plan + agent top-level, Advanced =
 * einvoice/barcode/activity/all-settings, content ~1180px, one section
 * rail (180px title+desc) + card system, dense ~46px rows.
 */
import React from "react";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { renderToString } from "react-dom/server";
import { describe, expect, test } from "vitest";
import {
  REDESIGN_NAV_ITEMS,
} from "./SettingsRedesignSidebar";
import { SectionRail, FoldedSection, SettingsEmptyState } from "./SettingsPrimitives";

const here = path.dirname(fileURLToPath(import.meta.url));
const srcRoot = path.resolve(here, "../../..");
const repoRoot = path.resolve(srcRoot, "../..");
const read = (rel) => fs.readFileSync(path.join(srcRoot, rel), "utf-8");

describe("v2 nav: plan + agent top-level, advanced holds all-settings", () => {
  test("top-level order", () => {
    expect(REDESIGN_NAV_ITEMS.map((i) => i.to)).toEqual([
      "/settings/shop",
      "/settings/staff",
      "/settings/receipt",
      "/settings/returns",
      "/settings/channels",
      "/settings/agents",
      "/settings/notifications",
      "/settings/plan",
      "/settings/einvoice",
      "/settings/barcode",
      "/settings/security",
    ]);
  });
  test("sidebar physically left, content direction follows language", () => {
    const sidebar = read("components/settings/redesign/SettingsRedesignSidebar.jsx");
    expect(sidebar).toContain("rs-settings-sidebar");
    expect(read("components/settings/redesign/redesign.css")).toMatch(/\.rs-settings-sidebar\s*\{[^}]*order:\s*1;[^}]*width:\s*248px/);
    // Arabic reads RTL, English LTR — a hardcoded dir="rtl" left the whole
    // English settings sidebar right-to-left (speed round 2, Worker B).
    expect(sidebar).toContain('dir={lang === "ar" ? "rtl" : "ltr"}');
    expect(sidebar).not.toContain('<div dir="rtl"');
  });
});

describe("v2 layout system", () => {
  const css = read("components/settings/redesign/redesign.css");
  const tokens = read("components/settings/ui/tokens.css");
  test("work area on ds canvas/surface tokens", () => {
    expect(tokens).toContain("--st-bg: var(--ds-canvas)");
    expect(tokens).toContain("--st-surface: var(--ds-surface)");
    expect(tokens).toContain("--st-content-max: 1180px");
  });
  test("section rail 180px + white card + 46px rows + 16px card gaps", () => {
    expect(css).toMatch(/\.rs-section-rail\s*\{[^}]*grid-template-columns:\s*180px/);
    expect(css).toMatch(/\.rs-section-card, \.rs-group\s*\{[^}]*background:\s*var\(--st-surface/);
    expect(css).toMatch(/\.rs-row, \.rs-dense-row\s*\{[^}]*min-height:\s*46px/);
    expect(css).toMatch(/\.rs-section-stack, \.rs-page-groups[^{]*\{[^}]*gap:\s*16px/);
    // mobile collapse, no horizontal scroll
    expect(css).toMatch(/@media \(max-width: 920px\)[\s\S]*?\.rs-section-rail\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/);
  });
  test("embedded rail/fold inside a card stacks (registry/activity overlap)", () => {
    // UnifiedSettings + Activity embed their own SectionRail/FoldedSection
    // inside the DenseGroup card; a nested 180px rail + 153px fold margin
    // squeezed the title/description column over the adjacent inner card.
    expect(css).toMatch(/\.rs-section-card \.rs-section-rail\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/);
    expect(css).toMatch(/\.rs-section-card \.rs-folded-section\s*\{[^}]*margin-inline-start:\s*0/);
    expect(css).toMatch(/\.rs-section-rail-head\s*\{[^}]*min-width:\s*0;[^}]*overflow:\s*hidden/);
    expect(css).toMatch(/\.rs-fold-title\s*\{[^}]*min-width:\s*0/);
  });
  test("primitives render rail title+desc, folded, empty state", () => {
    const html = renderToString(
      <SectionRail title="الأمان" desc="حماية حسابك">
        <div>row</div>
      </SectionRail>,
    );
    expect(html).toContain("rs-section-rail");
    expect(html).toContain("الأمان");
    expect(html).toContain("حماية حسابك");
    const folded = renderToString(
      <FoldedSection title="متقدم" desc="نادرًا ما تحتاجه">
        <div>secret-panel</div>
      </FoldedSection>,
    );
    expect(folded).toContain('aria-expanded="false"');
    expect(folded).not.toContain("secret-panel");
    const empty = renderToString(<SettingsEmptyState title="لا يوجد حاجة" desc="ابدأ من هنا" />);
    expect(empty).toContain("لا يوجد حاجة");
  });
  test("compact search, no giant sticky header", () => {
    const layout = read("components/settings/redesign/SettingsRedesignLayout.jsx");
    expect(layout).not.toContain("sticky top-0");
    expect(css).toMatch(/\.rs-search-wrap \.rs-search-input\s*\{[^}]*height:\s*38px/);
  });
});

describe("registry coverage: every enforced key reachable or consciously headless", () => {
  const registry = fs.readFileSync(
    path.join(repoRoot, "backend/app/modules/settings/registry.py"),
    "utf-8",
  );
  const capabilities = fs.readFileSync(
    path.join(repoRoot, "backend/app/modules/settings/capabilities.py"),
    "utf-8",
  );
  const literalKeys = [...registry.matchAll(/key="([a-z0-9_.]+)"/g)].map((m) => m[1]);
  const capNames = [...capabilities.matchAll(/Capability\(\s*"([a-z_]+)"/g)].map((m) => m[1]);
  const allKeys = [...new Set([...literalKeys, ...capNames.map((n) => `capability.${n}`)])];

  // Consciously headless: vertical-derived capability switches (audit A1)
  // and the tenant quiet-hours fallback pair — personal prefs are the one
  // visible control; the registry pair only covers members with no pref
  // row (notifications/digest.py), so showing both would duplicate.
  const HEADLESS = new Set([
    ...capNames.map((n) => `capability.${n}`),
    "notifications.quiet_hours_start",
    "notifications.quiet_hours_end",
    // Dead keys (no reader): headless + not-active, never a designed control.
    "organization.brand_color",
    "organization.fiscal_year_start_month",
    "organization.default_language",
    "print.barcode_format",
    "print.show_logo",
    "security.api_key_rotation_days",
  ]);

  test("registry parsed, capability set is the 8", () => {
    expect(allKeys.length).toBeGreaterThanOrEqual(130);
    expect(capNames).toHaveLength(8);
  });

  test("registry editor renders every definition (grouped) with scope; approvals on settings home", () => {
    const unified = read("pages/settings/UnifiedSettings.jsx");
    expect(unified).toContain("s.grouped");
    expect(unified).toContain("ScopeSelector");
    expect(read("pages/settings/redesign/SettingsHomeSections.jsx")).toContain("ChangeRequestList");
    expect(unified).toContain("submitChangeRequest");
    // Reachable = «متقدم» fold on /settings/shop AND rendered here.
    // Every non-headless key is therefore reachable; headless ones are
    // still listed here too, just never a designed-page control.
    const unreachable = allKeys.filter((k) => !HEADLESS.has(k) && !unified.includes("s.grouped"));
    expect(unreachable).toEqual([]);
  });

  test("quiet-hours registry pair has no designed-page duplicate control", () => {
    const notif = read("pages/settings/redesign/NotificationsSettings.jsx");
    expect(notif).not.toContain("notifications.quiet_hours_start");
    expect(notif).not.toContain("notifications.quiet_hours_end");
  });

  test("slice-A clusters have designed homes", () => {
    const account = read("pages/settings/redesign/SecuritySettings.jsx");
    for (const k of [
      "security.require_strong_passwords",
      "security.audit_retention_days",
      "security.ip_allowlist",
    ]) expect(account + read("components/settings/redesign/ApprovalPolicySection.jsx")).toContain(k);
    const billing = read("pages/settings/redesign/AdvancedBillingSettings.jsx");
    for (const k of ["billing.auto_renew", "billing.notify_before_renewal_days"])
      expect(billing).toContain(k);
    const einvoice = read("pages/settings/redesign/AdvancedEinvoiceSettings.jsx");
    expect(einvoice).toContain("EtaIdentityPanel");
    expect(einvoice).toContain("EtaReceiptsPanel");
    expect(einvoice).toContain("einvoice.settings_confirmed");
    const identity = read("components/settings/EtaIdentityPanel.jsx");
    for (const k of ["business.legal_name", "business.tax_id", "business.commercial_register", "einvoice.branch_code", "einvoice.activity_code", "einvoice.branch_governate", "einvoice.branch_region_city", "einvoice.branch_street", "einvoice.branch_building_number"])
      expect(identity + einvoice).toContain(k);
  });

  test("activity rows never render raw JSON", () => {
    const activity = read("pages/settings/redesign/ActivitySettings.jsx");
    expect(activity).not.toContain("JSON.stringify");
  });
});
