/**
 * Search-target regression test (integration): every combined-index entry must
 * land on a control that actually exists on its target page — as a controlId, a
 * DOM id, or a data-testid (W3's pages mark controls with rd-* testids, and the
 * highlight falls back to [data-testid="..."] when no DOM id exists).
 *
 * A search result that navigates to the right page but highlights nothing is a
 * broken promise (research §4.5: jump STRAIGHT to the control), so this test
 * reads the target page sources and fails loudly if any entry dangles. It reads
 * source, not a rendered DOM, because the dynamic rows (channel list) render
 * their testids from a template — see DYNAMIC_TEMPLATES below.
 */
import { describe, expect, test } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  settingsSearchEntries,
  searchSettingsEntries,
} from "@/components/settings/redesign/settingsSearchIndex";
import {
  REDESIGN_PAGE_MODULES,
  loadRedesignPageModule,
} from "@/components/settings/redesign/settingsRedesignRoutes";
import SettingsRedesignPlaceholder from "@/components/settings/redesign/SettingsRedesignPlaceholder";

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** Route → the page source that must carry the entry's control. */
const ROUTE_FILES = {
  "/settings/shop": ["ShopSettings.jsx", "registryClusters.js", "V2Sections.jsx"],
  "/settings/shop/hours": ["ShopSettings.jsx"],
  "/settings/shop/branches": ["ShopSettings.jsx"],
  "/settings/shop/branches/:branchId": ["BranchSettings.jsx"],
  "/settings/shop/inventory": ["ShopSettings.jsx", "registryClusters.js"],
  "/settings/shop/purchasing": ["ShopSettings.jsx", "registryClusters.js"],
  "/settings/shop/catalog": ["ShopSettings.jsx", "registryClusters.js"],
  "/settings/shop/policies": ["ShopSettings.jsx", "V2Sections.jsx"],
  "/settings/shop/approvals": ["SettingsHomeSections.jsx"],
  "/settings/shop/history": ["SettingsHomeSections.jsx"],
  "/settings/shop/advanced": ["SettingsHomeSections.jsx"],
  "/settings/staff": ["StaffSettings.jsx", "registryClusters.js"],
  "/settings/staff/pin": ["StaffSettings.jsx", "registryClusters.js"],
  "/settings/staff/permissions": ["StaffSettings.jsx", "registryClusters.js"],
  "/settings/staff/shift-cash": ["StaffSettings.jsx", "registryClusters.js"],
  "/settings/staff/policy": ["StaffSettings.jsx", "registryClusters.js"],
  "/settings/receipt": ["ReceiptSettings.jsx"],
  "/settings/receipt/tax": ["ReceiptSettings.jsx"],
  "/settings/receipt/payments": ["ReceiptSettings.jsx"],
  "/settings/returns": ["ReturnsSettings.jsx", "registryClusters.js"],
  "/settings/returns/discounts": ["ReturnsSettings.jsx", "registryClusters.js"],
  "/settings/returns/pricing": ["ReturnsSettings.jsx", "registryClusters.js"],
  "/settings/returns/deposit": ["ReturnsSettings.jsx", "registryClusters.js"],
  "/settings/channels": ["ChannelsSettings.jsx"],
  "/settings/channels/messenger-profile": ["ChannelsSettings.jsx"],
  "/settings/channels/whatsapp-templates": ["ChannelsSettings.jsx"],
  "/settings/channels/manual-connect": ["ChannelsSettings.jsx"],
  "/settings/notifications": ["NotificationsSettings.jsx"],
  "/settings/notifications/events": ["NotificationsSettings.jsx"],
  "/settings/notifications/delivery": ["NotificationsSettings.jsx"],
  "/settings/notifications/sounds": ["NotificationsSettings.jsx"],
  "/settings/notifications/quiet-hours": ["NotificationsSettings.jsx"],
  "/settings/notifications/test": ["NotificationsSettings.jsx"],
  "/settings/account": ["AccountSettings.jsx"],
  "/settings/account/closure": ["AccountSettings.jsx"],
  "/settings/security": ["SecuritySettings.jsx"],
  "/settings/security/password": ["SecuritySettings.jsx"],
  "/settings/security/two-factor": ["SecuritySettings.jsx"],
  "/settings/security/screen-lock": ["SecuritySettings.jsx"],
  "/settings/security/devices": ["SecuritySettings.jsx"],
  "/settings/security/email": ["SecuritySettings.jsx"],
  "/settings/security/policies": ["SecuritySettings.jsx"],
  "/settings/security/privacy": ["SecuritySettings.jsx"],
  "/settings/advanced/billing": ["AdvancedBillingSettings.jsx"],
  "/settings/advanced/billing/invoices": ["AdvancedBillingSettings.jsx"],
  "/settings/advanced/billing/renewal": ["AdvancedBillingSettings.jsx"],
  "/settings/advanced/einvoice": ["AdvancedEinvoiceSettings.jsx"],
  "/settings/advanced/einvoice/identity": ["AdvancedEinvoiceSettings.jsx"],
  "/settings/advanced/einvoice/defaults": ["AdvancedEinvoiceSettings.jsx"],
  "/settings/advanced/einvoice/receipts": ["AdvancedEinvoiceSettings.jsx"],
  "/settings/advanced/barcode": ["AdvancedBarcodeSettings.jsx"],
  "/settings/advanced/barcode/devices": ["AdvancedBarcodeSettings.jsx"],
  "/settings/plans": ["PlansSettings.jsx"],
  "/settings/plans/compare": ["PlansSettings.jsx"],
  "/settings/plans/request": ["PlansSettings.jsx"],
};

/**
 * Controls rendered from a template, not a literal: the entry's controlId is
 * real only when the interpolated value is one the page can actually render.
 * Channel ids come from frontend/src/lib/channels.js (whatsapp, messenger,
 * instagram, telegram, webchat, facebook).
 */
const DYNAMIC_TEMPLATES = [
  {
    // V2Sections PolicyTextRow: id={`policy-${policyKey}`}, keys in ShopSettings
    pattern: /^policy-(warranty|cancellation|shipping|ordering)$/,
    template: "id={`policy-${policyKey}`}",
  },
  {
    // ReceiptSettings.jsx: controlId={`receipt-ref-${m.value}`}
    pattern: /^receipt-ref-(card|wallet)$/,
    template: "controlId={`receipt-ref-${m.value}`}",
  },
  {
    // ChannelsSettings.jsx: <div data-testid={`rd-channel-${channel.id}`}>
    pattern: /^rd-channel-(whatsapp|messenger|instagram|telegram|webchat|facebook)$/,
    template: 'data-testid={`rd-channel-${channel.id}`}',
  },
];

function pageSource(file) {
  return fs.readFileSync(path.join(HERE, file), "utf-8");
}

function controlExists(source, controlId) {
  if (
    source.includes(`controlId="${controlId}"`) ||
    // registryClusters.js declares controlIds as explicit string literals
    source.includes(`"${controlId}"`) ||
    source.includes(`id="${controlId}"`) ||
    source.includes(`data-testid="${controlId}"`)
  ) {
    return true;
  }
  return DYNAMIC_TEMPLATES.some(
    ({ pattern, template }) => pattern.test(controlId) && source.includes(template),
  );
}

describe("search entries resolve to real controls", () => {
  test("no entry points at the removed API page", () => {
    for (const entry of settingsSearchEntries) {
      expect(entry.route).not.toBe("/settings/advanced/api");
    }
  });

  test("every entry's controlId exists on its target page", () => {
    const failures = [];
    for (const entry of settingsSearchEntries) {
      if (!entry.controlId) continue; // deep-link to a non-settings screen (sizes)
      const files = ROUTE_FILES[entry.route];
      if (!files) continue; // outside the redesign pages (e.g. /cashier/products/new)
      const source = files.map(pageSource).join("\n");
      if (!controlExists(source, entry.controlId)) {
        failures.push(`${entry.id} -> ${entry.route} # ${entry.controlId}`);
      }
    }
    expect(failures).toEqual([]);
  });

  // UX-pass Part 2 #4: a result is only real if its ROUTE renders the real
  // page. When the route->module mapping named nonexistent files, every
  // result landed on the «قيد التجهيز» placeholder despite valid controlIds.
  test("every entry route loads its real page module, never the placeholder", async () => {
    const routeToModuleKey = {
      "/settings/shop": "shop",
      "/settings/shop/hours": "shop",
      "/settings/shop/branches": "shop",
      "/settings/shop/branches/:branchId": "branch",
      "/settings/shop/inventory": "shop",
      "/settings/shop/purchasing": "shop",
      "/settings/shop/catalog": "shop",
      "/settings/shop/policies": "shop",
      "/settings/shop/approvals": "shop",
      "/settings/shop/history": "shop",
      "/settings/shop/advanced": "shop",
      "/settings/staff": "staff",
      "/settings/staff/pin": "staff",
      "/settings/staff/permissions": "staff",
      "/settings/staff/shift-cash": "staff",
      "/settings/staff/policy": "staff",
      "/settings/receipt": "receipt",
      "/settings/receipt/tax": "receipt",
      "/settings/receipt/payments": "receipt",
      "/settings/returns": "returns",
      "/settings/returns/discounts": "returns",
      "/settings/returns/pricing": "returns",
      "/settings/returns/deposit": "returns",
      "/settings/channels": "channels",
      "/settings/channels/messenger-profile": "channels",
      "/settings/channels/whatsapp-templates": "channels",
      "/settings/channels/manual-connect": "channels",
      "/settings/notifications": "notifications",
      "/settings/notifications/events": "notifications",
      "/settings/notifications/delivery": "notifications",
      "/settings/notifications/sounds": "notifications",
      "/settings/notifications/quiet-hours": "notifications",
      "/settings/notifications/test": "notifications",
      "/settings/account": "account",
      "/settings/account/closure": "account",
      "/settings/security": "security",
      "/settings/security/password": "security",
      "/settings/security/two-factor": "security",
      "/settings/security/screen-lock": "security",
      "/settings/security/devices": "security",
      "/settings/security/email": "security",
      "/settings/security/policies": "security",
      "/settings/security/privacy": "security",
      "/settings/advanced/billing": "advanced/billing",
      "/settings/advanced/billing/invoices": "advanced/billing",
      "/settings/advanced/billing/renewal": "advanced/billing",
      "/settings/advanced/einvoice": "advanced/einvoice",
      "/settings/advanced/einvoice/identity": "advanced/einvoice",
      "/settings/advanced/einvoice/defaults": "advanced/einvoice",
      "/settings/advanced/einvoice/receipts": "advanced/einvoice",
      "/settings/advanced/barcode": "advanced/barcode",
      "/settings/advanced/barcode/devices": "advanced/barcode",
    };
    const checked = new Set();
    const toLoad = [];
    for (const entry of settingsSearchEntries) {
      const key = routeToModuleKey[entry.route];
      if (!key) {
        // Non-redesign destinations: sizes/colours live on the product
        // screen (route exists in cashier/CashierApp.jsx); the agent page
        // is a real settings-adjacent page outside the redesign shell.
        expect(
          [
            "/cashier/products/new",
            "/settings/agents",
            "/settings/agents/language",
            "/settings/agents/console",
            "/settings/agents/knowledge",
            "/settings/agents/assistant",
            "/settings/agents/reply",
            "/settings/agents/recording",
            "/settings/agents/advanced",
            "/settings/plans",
            "/settings/plans/compare",
            "/settings/plans/request",
          ],
          entry.id,
        ).toContain(entry.route);
      }
    }
    // Load every redesign route module, not only routes search happens to
    // cover today: a mapping typo must fail here even for an unsearched page.
    for (const [route, key] of Object.entries(routeToModuleKey)) {
      checked.add(key);
      toLoad.push([route, REDESIGN_PAGE_MODULES[key]]);
    }
    const mods = await Promise.all(toLoad.map(([, fileName]) => loadRedesignPageModule(fileName)));
    toLoad.forEach(([route], i) => {
      expect(mods[i].default, `${route} fell back to the placeholder`).not.toBe(
        SettingsRedesignPlaceholder,
      );
    });
    expect(checked.size).toBe(new Set(Object.values(routeToModuleKey)).size);
  }, 60000);

  test("«ضريبة» lands on the receipt page tax control; «مقاس» on the product screen", () => {
    const tax = searchSettingsEntries(settingsSearchEntries, "ضريبة");
    expect(tax[0]?.route).toBe("/settings/receipt/tax");
    expect(tax[0]?.controlId).toBe("receipt-tax-rate");
    const size = searchSettingsEntries(settingsSearchEntries, "مقاس");
    expect(size[0]?.route).toBe("/cashier/products/new");
  });

  test("split function pages are the top search hit for their own words", () => {
    const cases = [
      ["خصم", "/settings/returns/discounts"],
      ["طابعة", "/settings/advanced/barcode/devices"],
      ["سياسات التجديد", "/settings/advanced/billing/renewal"],
      ["بيانات المنشأة", "/settings/advanced/einvoice/identity"],
      ["قائمة الإيصالات", "/settings/advanced/einvoice/receipts"],
      ["مقارنة الخطط", "/settings/plans/compare"],
      ["تسجيل المكالمات", "/settings/agents/recording"],
      ["مساعد المتجر", "/settings/agents/assistant"],
      ["وكيل الرد", "/settings/agents/reply"],
      ["فواتير الاشتراك", "/settings/advanced/billing/invoices"],
      ["تغيير الخطة", "/settings/plans/request"],
    ];
    for (const [query, route] of cases) {
      expect(searchSettingsEntries(settingsSearchEntries, query)[0]?.route, query).toBe(route);
    }
  });

  test("every fragment entry has a breadcrumb (filled at integration)", () => {
    const missing = settingsSearchEntries
      .filter((entry) => !entry.breadcrumb)
      .map((entry) => entry.id);
    expect(missing).toEqual([]);
  });
});
