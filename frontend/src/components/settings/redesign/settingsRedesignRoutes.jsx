/**
 * The redesign route tree under /settings — new routes, old→new redirects, and the
 * one stay (/settings/agents lives in App.jsx, unchanged).
 *
 * Each page is loaded through a VARIABLE dynamic import with a .catch to the
 * placeholder, so a failed chunk load degrades instead of crashing the shell.
 * The catch must never be what normally renders: REDESIGN_PAGE_MODULES below
 * names the REAL files under pages/settings/redesign/, and the route tests
 * prove every mapped file exists and loads to its real page — not the
 * placeholder. (UX-pass Part 2 #3: this map once guessed *Page file names
 * that never existed, so all 12 pages silently rendered «قيد التجهيز».)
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
import { Navigate, useLocation } from "react-router-dom";
import SettingsRedesignPlaceholder from "./SettingsRedesignPlaceholder";

/** Lazy, not static: the receipts queue must not pull SettingsSection into the shell chunk. */
const SettingsSectionLazy = lazy(() => import("@/pages/settings/SettingsSection"));

/** Route → sibling module file (under frontend/src/pages/settings/redesign/). */
export const REDESIGN_PAGE_MODULES = {
  shop: "ShopSettings",
  branch: "BranchSettings",
  staff: "StaffSettings",
  receipt: "ReceiptSettings",
  returns: "ReturnsSettings",
  channels: "ChannelsSettings",
  notifications: "NotificationsSettings",
  account: "AccountSettings",
  plan: "PlanSettings",
  einvoice: "AdvancedEinvoiceSettings",
  barcode: "AdvancedBarcodeSettings",
  approvals: "ApprovalsSettings",
  activity: "ActivitySettings",
  registry: "RegistrySettings",
};

/**
 * One explicit loader per page. The old variable-specifier import made Vite
 * glob the whole directory: every `*.test.jsx` sibling shipped as a lazy
 * chunk in production dist (14 test chunks, 84K, measured 2026-12-08), and
 * a wrong file name rejected at runtime instead of failing the build.
 * Explicit specifiers fail the build on a typo, ship only real pages, and
 * double as the preload table below. The tests still pin every mapped name
 * to a real file that loads to a non-placeholder component.
 */
const REDESIGN_PAGE_LOADERS = {
  ShopSettings: () => import("@/pages/settings/redesign/ShopSettings.jsx"),
  BranchSettings: () => import("@/pages/settings/redesign/BranchSettings.jsx"),
  StaffSettings: () => import("@/pages/settings/redesign/StaffSettings.jsx"),
  ReceiptSettings: () => import("@/pages/settings/redesign/ReceiptSettings.jsx"),
  ReturnsSettings: () => import("@/pages/settings/redesign/ReturnsSettings.jsx"),
  ChannelsSettings: () => import("@/pages/settings/redesign/ChannelsSettings.jsx"),
  NotificationsSettings: () => import("@/pages/settings/redesign/NotificationsSettings.jsx"),
  AccountSettings: () => import("@/pages/settings/redesign/AccountSettings.jsx"),
  AdvancedEinvoiceSettings: () =>
    import("@/pages/settings/redesign/AdvancedEinvoiceSettings.jsx"),
  AdvancedBarcodeSettings: () =>
    import("@/pages/settings/redesign/AdvancedBarcodeSettings.jsx"),
  PlanSettings: () => import("@/pages/settings/redesign/PlanSettings.jsx"),
  ApprovalsSettings: () =>
    import("@/pages/settings/redesign/ApprovalsSettings.jsx"),
  ActivitySettings: () =>
    import("@/pages/settings/redesign/ActivitySettings.jsx"),
  RegistrySettings: () => import("@/pages/settings/redesign/RegistrySettings.jsx"),
};

const pageModuleCache = new Map();

/**
 * Load one redesign page module, falling back to the placeholder only if the
 * chunk genuinely fails to load. Cached: a preload and the later navigation
 * share one promise, so hovering a sidebar item warms the exact chunk the
 * click will render.
 */
export function loadRedesignPageModule(fileName) {
  if (!pageModuleCache.has(fileName)) {
    const loader = REDESIGN_PAGE_LOADERS[fileName];
    pageModuleCache.set(
      fileName,
      loader
        ? loader().catch(() => ({ default: SettingsRedesignPlaceholder }))
        : Promise.resolve({ default: SettingsRedesignPlaceholder }),
    );
  }
  return pageModuleCache.get(fileName);
}

/** Route → page-module key, for preloading by the address the owner taps. */
const ROUTE_TO_MODULE_KEY = {
  "/settings/shop": "shop",
  "/settings/staff": "staff",
  "/settings/receipt": "receipt",
  "/settings/returns": "returns",
  "/settings/channels": "channels",
  "/settings/notifications": "notifications",
  "/settings/account": "account",
  "/settings/plan": "plan",
  "/settings/einvoice": "einvoice",
  "/settings/barcode": "barcode",
  "/settings/approvals": "approvals",
  "/settings/activity": "activity",
  "/settings/registry": "registry",
};

/**
 * Warm a settings page chunk before navigation (sidebar hover/focus, idle
 * preload in the layout). Returns the shared load promise, or null for a
 * route this table does not own. Page chunks are 2–27K; the 3–6s white
 * page was the serial chunk → access → data waterfall, not chunk size —
 * preloading removes the first step, the nested Suspense in the layout
 * removes the second.
 */
export function preloadRedesignRoute(route) {
  const key = ROUTE_TO_MODULE_KEY[route] || (route?.startsWith("/settings/channels/") ? "channels" : null);
  if (!key) return null;
  return loadRedesignPageModule(REDESIGN_PAGE_MODULES[key]);
}

/** Warm every redesign page chunk (idle time in the settings shell). */
export function preloadAllRedesignRoutes() {
  return Object.keys(ROUTE_TO_MODULE_KEY).map((route) => preloadRedesignRoute(route));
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
  plan: redesignLazyPage(REDESIGN_PAGE_MODULES.plan),
  einvoice: redesignLazyPage(REDESIGN_PAGE_MODULES.einvoice),
  barcode: redesignLazyPage(REDESIGN_PAGE_MODULES.barcode),
  approvals: redesignLazyPage(REDESIGN_PAGE_MODULES.approvals),
  activity: redesignLazyPage(REDESIGN_PAGE_MODULES.activity),
  registry: redesignLazyPage(REDESIGN_PAGE_MODULES.registry),
};

/** Every new route the redesign owns. */
export const REDESIGN_ROUTES = [
  "/settings/shop",
  "/settings/shop/branches/:branchId",
  "/settings/staff",
  "/settings/receipt",
  "/settings/returns",
  "/settings/channels",
  "/settings/channels/:channel",
  "/settings/notifications",
  "/settings/account",
  "/settings/plan",
  "/settings/einvoice",
  "/settings/barcode",
  "/settings/approvals",
  "/settings/activity",
  "/settings/registry",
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
  // Retired pages (2026-12-11): functions live on the main settings page.
  { from: "/settings/all", to: "/settings/registry" },
  { from: "/settings/advanced/activity", to: "/settings/activity" },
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
  { from: "/settings/billing", to: "/settings/plan" },
  { from: "/settings/billing/:page", to: "/settings/plan" },
  { from: "/settings/advanced/einvoice", to: "/settings/einvoice" },
  { from: "/settings/einvoice/:page", to: "/settings/einvoice" },
  { from: "/settings/usage", to: "/settings/agents" },
  { from: "/settings/ai", to: "/settings/agents" },
  { from: "/settings/policies", to: "/settings/returns" },
  { from: "/settings/pos", to: "/settings/staff" },
  { from: "/settings/pos/pos-settings", to: "/settings/staff" },
  { from: "/settings/pos/registers-and-devices", to: "/settings/barcode" },
  { from: "/settings/pos/devices", to: "/settings/barcode" },
  { from: "/settings/pos/collection-methods", to: "/settings/receipt" },
  { from: "/settings/pos/shifts", to: "/settings/staff" },
  { from: "/settings/pos/cash-movement", to: "/settings/staff" },
  { from: "/settings/pos/invoices-and-receipts", to: "/settings/receipt" },
  { from: "/settings/pos/print", to: "/settings/receipt" },
  { from: "/settings/pos/shop", to: "/settings/shop" },
  { from: "/settings/pos/policy", to: "/settings/returns" },
  { from: "/settings/pos/einvoice", to: "/settings/einvoice" },
  { from: "/settings/pos/:page", to: "/settings/staff" },
  // Duplicate old surfaces retired: one home per setting (audit F P2-34).
  { from: "/settings/channels/data-sync", to: "/settings/channels" },
  { from: "/settings/channels/external-integrations", to: "/settings/channels" },
  { from: "/settings/channels/connection-health", to: "/settings/channels" },
  { from: "/settings/store/business-policies", to: "/settings/returns" },
  // P3 (2026-12-16): «متقدمة» is gone; plan/e-invoice/barcode are plain
  // pages, and the two plan pages merged into /settings/plan.
  { from: "/settings/advanced/billing", to: "/settings/plan" },
  { from: "/settings/advanced/barcode", to: "/settings/barcode" },
  { from: "/settings/plans", to: "/settings/plan?tab=compare" },
  { from: "/settings/billing/plans", to: "/settings/plan?tab=compare" },
  { from: "/settings/store/:page", to: "/settings/shop" },
];

/**
 * The full redesign route objects. `pages` is the page-component map (the lazy pages
 * in App.jsx, stubs in tests): { shop, branch, staff, receipt, returns, channels,
 * notifications, account, plan, einvoice, barcode, approvals, activity,
 * registry }.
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
    { path: "/settings/channels/:channel", element: page(pages.channels) },
    { path: "/settings/notifications", element: page(pages.notifications) },
    { path: "/settings/account", element: page(pages.account) },
    { path: "/settings/plan", element: page(pages.plan) },
    { path: "/settings/einvoice", element: page(pages.einvoice) },
    { path: "/settings/barcode", element: page(pages.barcode) },
    { path: "/settings/approvals", element: page(pages.approvals) },
    { path: "/settings/activity", element: page(pages.activity) },
    { path: "/settings/registry", element: page(pages.registry) },
    // The receipts queue stays alive but unlisted — do not redirect it.
    {
      path: "/settings/einvoice/receipts",
      element: React.createElement(SettingsSectionLazy, { section: "einvoice", page: "receipts" }),
    },
    // Unknown settings address: back to the shop page inside the shell,
    // not the global 404 that loses sidebar/search recovery.
    { path: "/settings/*", element: redirect("/settings/shop") },
  ];
}

/**
 * /settings/plans → the merged plan page's compare tab, preserving the
 * ?plan=&channel= context plan locks pass in (a plain Navigate to a
 * string would drop it).
 */
export function PlansRedirect() {
  const { search } = useLocation();
  const params = new URLSearchParams(search);
  params.set("tab", "compare");
  return React.createElement(Navigate, { to: `/settings/plan?${params.toString()}`, replace: true });
}
