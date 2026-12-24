/**
 * P1 dashboard declutter (2026-12-16) — the decisions, pinned:
 * - «إضافة منتج» is a button inside Products, not a sidebar entry.
 * - «موقعي» and «النظرة العامة» stay and were improved (HAMED: important,
 *   never delete them or the website nav entry).
 * - Ledger summaries are one strip ABOVE the table on the seven ledger
 *   pages; returns/exchanges logs are untouched by this round.
 * - Coming-soon sections (loyalty, stored quick replies) are deleted.
 * - Dead pages are deleted; /design-system is platform-admin only.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

const SRC = (rel) => fs.readFileSync(path.resolve(__dirname, rel), "utf8");
const exists = (rel) => fs.existsSync(path.resolve(__dirname, rel));

describe("P1 declutter — navigation", () => {
  it("no add-product sidebar entry; the route and in-page button stay", () => {
    const nav = SRC("../cashier/components/layout/navItems.js");
    expect(nav).not.toContain('to: "/products/new"');
    expect(nav).toContain('pathname === "/products/new"'); // page title still names it
    const catalog = SRC("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(catalog).toContain("catalog-add-product-empty");
  });

  it("«موقعي» page and nav entry stay", () => {
    expect(exists("./Websites.jsx")).toBe(true);
    expect(SRC("../components/dashboard/Sidebar.jsx")).toContain('to: "/website"');
    expect(SRC("../App.jsx")).toContain('<Route path="/website"');
  });

  it("«النظرة العامة» (brand marketing overview) stays with its summary strip", () => {
    const overview = SRC("./brandMarketing/pages/OverviewPage.jsx");
    expect(overview).toContain("marketing-overview-summary");
    expect(overview).toContain("نظرة عامة");
  });
});

describe("P1 declutter — ledger summary strips", () => {
  const LEDGER_PAGES = [
    "suppliers", "expenses", "labels", "inventory.movements",
  ];
  it.each(LEDGER_PAGES)("%s: summary strip renders above the table", (page) => {
    const source = SRC(`../cashier/routes/_authed/${page}.jsx`);
    expect(source).toContain('<LedgerStats variant="strip"');
    expect(source.indexOf('<LedgerStats variant="strip"')).toBeLessThan(
      source.indexOf("<DataTable")
    );
  });

  it.each([["shifts", "shifts-summary", "<DataTable"], ["activity-log", "stat.today", "<table"]])(
    "%s: its own summary renders above the table (100% pages replaced LedgerStats)",
    (page, marker, table) => {
      const source = SRC(`../cashier/routes/_authed/${page}.jsx`);
      expect(source).toContain(marker);
      expect(source.indexOf(marker)).toBeLessThan(source.indexOf(table));
    },
  );

  it("purchases: its own summary strip (owed biggest, aging + alerts) renders above the table", () => {
    // Purchases 100% replaced the shared LedgerStats strip with a bespoke
    // one (server summary + aging + overdue alerts); the P1 decision —
    // one summary strip above the table, never a card grid — still holds.
    const source = SRC("../cashier/routes/_authed/purchases.jsx");
    expect(source).toContain("Summary ONCE");
    expect(source.indexOf("Summary ONCE")).toBeLessThan(source.indexOf("<DataTable"));
  });

  it("returns/exchanges logs keep the old card grid — untouched this round", () => {
    for (const page of ["returns.log", "exchanges.log"]) {
      const source = SRC(`../cashier/routes/_authed/${page}.jsx`);
      expect(source).not.toContain('variant="strip"');
    }
  });
});

describe("P1 declutter — coming-soon and dead code", () => {
  it("loyalty and stored-quick-replies sections are gone", () => {
    expect(SRC("./settings/redesign/ReturnsSettings.jsx")).not.toContain('id="loyalty"');
    expect(SRC("./settings/redesign/ChannelsSettings.jsx")).not.toContain("rd-quick-replies-note");
  });

  it("dead pages are deleted", () => {
    for (const rel of [
      "../cashier/components/products/BatchProductIntake.jsx",
      "./settings/SecuritySettings.jsx",
      "./settings/ProfileSettings.jsx",
      "./settings/TeamSettings.jsx",
      "./settings/WorkspaceSettings.jsx",
      "./settings/SettingsSection.jsx",
    ]) {
      expect(exists(rel), rel).toBe(false);
    }
  });

  it("einvoice receipts render in the redesign shell, not the old section page", () => {
    expect(exists("./settings/redesign/EinvoiceReceiptsSettings.jsx")).toBe(true);
    expect(SRC("../App.jsx")).toContain("redesignLazyPages.einvoiceReceipts");
  });

  it("/design-system is platform-admin only", () => {
    const page = SRC("./DesignSystem.jsx");
    expect(page).toContain("is_platform_admin");
    expect(page).toContain('<Navigate to="/dashboard" replace />');
  });

  it("analytics summary is one strip; customers counts live on filter chips", () => {
    expect(SRC("./Analytics.jsx")).toContain("analytics-summary-strip");
    const customers = SRC("./Customers.jsx");
    expect(customers).not.toContain("Top Rich Metric Cards");
    expect(customers).toContain("count: metrics?.vips");
  });

  it("home AI figures live in one assistant card", () => {
    const home = SRC("../apparel/dashboard/homepage/Homepage.jsx");
    expect(home).toContain("home.command.assistant.cost");
    expect(home).not.toContain("apparel-ai-strip");
  });
});
