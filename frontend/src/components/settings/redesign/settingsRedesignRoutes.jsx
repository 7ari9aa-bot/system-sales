/**
 * The redesign route tree under /settings — new routes, old→new redirects, and the
 * two stays (/settings/agents and /settings/all live in App.jsx, unchanged).
 *
 * Sibling pages do NOT exist on this branch yet. Each page is loaded through a
 * VARIABLE dynamic import with a .catch to the placeholder, so the branch builds and
 * tests with the files absent; when the sibling files land, the same import resolves
 * to them and the placeholder never renders. The coordinator wires the real files at
 * integration.
 *
 * Module file names below (REDESIGN_PAGE_MODULES) are the shell's guess at the names
 * the siblings will use — the coordinator confirms/renames them at integration; the
 * mapping is the one place that names them, so a rename is one edit.
 *
 * Routes are plain route objects (useRoutes/matchRoutes-compatible) so tests can
 * exercise react-router's real matching — including static-beats-param ranking for
 * the einvoice receipts exception — without a browser. App.jsx mounts the literal JSX
 * mirror of these objects (not a .map over them): the manifest and phase-1 tests read
 * App.jsx source for <Route path="...">, so generated routes would go unserved by
 * their checks. The source test in settingsRedesignRoutes.test.jsx parses App.jsx and
 * proves the literal list matches this table exactly — edit both.
 */
import React, { lazy } from "react";
import { Navigate } from "react-router-dom";
import SettingsRedesignPlaceholder from "./SettingsRedesignPlaceholder";

/** Lazy, not static: the receipts queue must not pull SettingsSection into the shell chunk. */
const SettingsSectionLazy = lazy(() => import("@/pages/settings/SettingsSection"));

/** Route → sibling module file (under frontend/src/pages/settings/redesign/). */
export const REDESIGN_PAGE_MODULES = {
  shop: "ShopSettingsPage",
  branch: "BranchSettingsPage",
  staff: "StaffSettingsPage",
  receipt: "ReceiptSettingsPage",
  returns: "ReturnsSettingsPage",
  channels: "ChannelsSettingsPage",
  notifications: "NotificationsSettingsPage",
  account: "AccountSettingsPage",
  "advanced/einvoice": "AdvancedEinvoicePage",
  "advanced/barcode": "AdvancedBarcodePage",
  "advanced/billing": "AdvancedBillingPage",
  "advanced/activity": "AdvancedActivityPage",
  "advanced/api": "AdvancedApiPage",
};

/**
 * Load one sibling page module, falling back to the placeholder when the file has
 * not landed yet. The variable specifier is deliberate: Vite turns it into a glob
 * import, so a missing file rejects at runtime (caught here) instead of failing
 * the build at bundle time.
 */
export function loadRedesignPageModule(fileName) {
  return import(`@/pages/settings/redesign/${fileName}.jsx`).catch(() => ({
    default: SettingsRedesignPlaceholder,
  }));
}

function redesignLazyPage(fileName) {
  return lazy(() => loadRedesignPageModule(fileName));
}

/** The lazy page components App.jsx mounts, keyed like createSettingsRedesignRoutes' `pages`. */
export const redesignLazyPages = {
  shop: redesignLazyPage(REDESIGN_PAGE_MODULES.shop),
  branch: redesignLazyPage(REDESIGN_PAGE_MODULES.branch),
  staff: redesignLazyPage(REDESIGN_PAGE_MODULES.staff),
  receipt: redesignLazyPage(REDESIGN_PAGE_MODULES.receipt),
  returns: redesignLazyPage(REDESIGN_PAGE_MODULES.returns),
  channels: redesignLazyPage(REDESIGN_PAGE_MODULES.channels),
  notifications: redesignLazyPage(REDESIGN_PAGE_MODULES.notifications),
  account: redesignLazyPage(REDESIGN_PAGE_MODULES.account),
  advanced: {
    einvoice: redesignLazyPage(REDESIGN_PAGE_MODULES["advanced/einvoice"]),
    barcode: redesignLazyPage(REDESIGN_PAGE_MODULES["advanced/barcode"]),
    billing: redesignLazyPage(REDESIGN_PAGE_MODULES["advanced/billing"]),
    activity: redesignLazyPage(REDESIGN_PAGE_MODULES["advanced/activity"]),
    api: redesignLazyPage(REDESIGN_PAGE_MODULES["advanced/api"]),
  },
};

/** Every new route the redesign owns. */
export const REDESIGN_ROUTES = [
  "/settings/shop",
  "/settings/shop/branches/:branchId",
  "/settings/staff",
  "/settings/receipt",
  "/settings/returns",
  "/settings/channels",
  "/settings/notifications",
  "/settings/account",
  "/settings/advanced/einvoice",
  "/settings/advanced/barcode",
  "/settings/advanced/billing",
  "/settings/advanced/activity",
  "/settings/advanced/api",
];

/**
 * Old → new redirects, as data (the route objects below are built from this table,
 * so the table and the router cannot drift apart).
 *
 * POS mapping: pos-settings → staff (cashier settings); registers-and-devices and
 * the legacy devices alias → advanced/barcode (devices); collection-methods →
 * receipt; shifts + cash-movement → staff; invoices-and-receipts + print → receipt;
 * shop → shop; policy → returns (the return policy lives there); einvoice →
 * advanced/einvoice; any other /settings/pos/* → staff (no clean target).
 */
export const SETTINGS_REDESIGN_REDIRECTS = [
  { from: "/settings", to: "/settings/shop" },
  { from: "/settings/profile", to: "/settings/account" },
  { from: "/settings/workspace", to: "/settings/shop" },
  { from: "/settings/workspace/:section", to: "/settings/shop" },
  { from: "/settings/team", to: "/settings/staff" },
  { from: "/settings/team/:section", to: "/settings/staff" },
  { from: "/settings/team/members", to: "/settings/staff" },
  { from: "/settings/members", to: "/settings/staff" },
  { from: "/settings/locations", to: "/settings/shop" },
  { from: "/settings/locations/:page", to: "/settings/shop" },
  { from: "/settings/locations/all-branches", to: "/settings/shop" },
  { from: "/settings/security", to: "/settings/account" },
  { from: "/settings/email", to: "/settings/account" },
  { from: "/settings/login", to: "/settings/account" },
  { from: "/settings/billing", to: "/settings/advanced/billing" },
  { from: "/settings/billing/:page", to: "/settings/advanced/billing" },
  { from: "/settings/einvoice", to: "/settings/advanced/einvoice" },
  { from: "/settings/einvoice/:page", to: "/settings/advanced/einvoice" },
  { from: "/settings/usage", to: "/settings/agents" },
  { from: "/settings/policies", to: "/settings/returns" },
  { from: "/settings/pos", to: "/settings/staff" },
  { from: "/settings/pos/pos-settings", to: "/settings/staff" },
  { from: "/settings/pos/registers-and-devices", to: "/settings/advanced/barcode" },
  { from: "/settings/pos/devices", to: "/settings/advanced/barcode" },
  { from: "/settings/pos/collection-methods", to: "/settings/receipt" },
  { from: "/settings/pos/shifts", to: "/settings/staff" },
  { from: "/settings/pos/cash-movement", to: "/settings/staff" },
  { from: "/settings/pos/invoices-and-receipts", to: "/settings/receipt" },
  { from: "/settings/pos/print", to: "/settings/receipt" },
  { from: "/settings/pos/shop", to: "/settings/shop" },
  { from: "/settings/pos/policy", to: "/settings/returns" },
  { from: "/settings/pos/einvoice", to: "/settings/advanced/einvoice" },
  { from: "/settings/pos/:page", to: "/settings/staff" },
];

/**
 * The full redesign route objects. `pages` is the page-component map (the lazy pages
 * in App.jsx, stubs in tests): { shop, branch, staff, receipt, returns, channels,
 * notifications, account, advanced: { einvoice, barcode, billing, activity, api } }.
 *
 * The einvoice receipts queue is the one exception to the einvoice redirect: it stays
 * alive but unlisted, rendering the old section page. It is registered BEFORE the
 * :page redirect so static-beats-param ranking serves it.
 */
export function redesignRouteObjects(pages) {
  const page = (component) => React.createElement(component);
  const redirect = (to) => React.createElement(Navigate, { to, replace: true });
  return [
    ...SETTINGS_REDESIGN_REDIRECTS.map(({ from, to }) => ({
      path: from,
      element: redirect(to),
    })),
    { path: "/settings/shop", element: page(pages.shop) },
    { path: "/settings/shop/branches/:branchId", element: page(pages.branch) },
    { path: "/settings/staff", element: page(pages.staff) },
    { path: "/settings/receipt", element: page(pages.receipt) },
    { path: "/settings/returns", element: page(pages.returns) },
    { path: "/settings/channels", element: page(pages.channels) },
    { path: "/settings/notifications", element: page(pages.notifications) },
    { path: "/settings/account", element: page(pages.account) },
    { path: "/settings/advanced/einvoice", element: page(pages.advanced.einvoice) },
    { path: "/settings/advanced/barcode", element: page(pages.advanced.barcode) },
    { path: "/settings/advanced/billing", element: page(pages.advanced.billing) },
    { path: "/settings/advanced/activity", element: page(pages.advanced.activity) },
    { path: "/settings/advanced/api", element: page(pages.advanced.api) },
    // The receipts queue stays alive but unlisted — do not redirect it.
    {
      path: "/settings/einvoice/receipts",
      element: React.createElement(SettingsSectionLazy, { section: "einvoice" }),
    },
  ];
}
