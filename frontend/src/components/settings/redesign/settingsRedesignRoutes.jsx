/**
 * The redesign route tree under /settings — new routes, old→new redirects, and the
 * one stay (/settings/agents lives in App.jsx, unchanged).
 *
 * Shop and account are independent function pages (HAMED, 2026-12-16):
 * /settings/shop/<function> and /settings/account/<function>, each route
 * mounting the same lazy page component with its `page` prop, so a page
 * shows one function only and loads only its own data. Security is its
 * own area (/settings/security/*, PR 378) — account keeps profile and
 * closure only, and the old account security addresses redirect there.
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
import React from "react";
import { lazyWithRetry as lazy } from "@/lib/routeResilience";
import { Navigate, useLocation } from "react-router-dom";
import SettingsRedesignPlaceholder from "./SettingsRedesignPlaceholder";
import { SETTINGS_READ } from "@/lib/settingsAccess";


/**
 * The virtual section a redesign route answers as, for the route guard,
 * the sidebar and settings search — one rule in one place, so the three
 * can never disagree about who may open a page.
 *
 * Personal pages edit the signed-in person (own password/devices/email,
 * own notification channels/sounds/quiet hours/test) and stay open to
 * every member. Shop pages need settings:read: channels and the
 * notification EVENTS (store keys). Shop security policies, customer
 * privacy and the screen lock are tenant policy — owner only, like
 * Advanced. Screen lock is `team.session_timeout_minutes`, a tenant
 * key for every shop device, not a personal preference.
 */
export function redesignSectionForPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  if (path === "/settings/account" || path.startsWith("/settings/account/")) {
    return { personal: true };
  }
  // Owner-only function pages (2026-12-16 split): direct address included,
  // not just hidden nav links.
  if (
    path === "/settings/security/policies" ||
    path === "/settings/security/privacy" ||
    path === "/settings/security/screen-lock" ||
    path === "/settings/shop/approvals" ||
    path === "/settings/shop/history" ||
    path === "/settings/shop/advanced" ||
    path === "/settings/approvals" ||
    path === "/settings/activity" ||
    path === "/settings/registry"
  ) {
    return { permission: SETTINGS_READ, roles: ["owner"] };
  }
  if (path === "/settings/security" || path.startsWith("/settings/security/")) {
    return { personal: true };
  }
  if (path === "/settings/notifications/events") {
    return { permission: SETTINGS_READ };
  }
  if (path === "/settings/notifications" || path.startsWith("/settings/notifications/")) {
    return { personal: true };
  }
  if (path === "/settings/plan" || path.startsWith("/settings/plan/")) {
    return { permission: SETTINGS_READ, roles: ["owner", "billing_manager"] };
  }
  if (
    path === "/settings/einvoice" || path.startsWith("/settings/einvoice/") ||
    path === "/settings/barcode" || path.startsWith("/settings/barcode/")
  ) {
    return { permission: SETTINGS_READ, roles: ["owner"] };
  }
  if (
    path === "/settings/shop" ||
    path.startsWith("/settings/shop/") ||
    path === "/settings/staff" ||
    path.startsWith("/settings/staff/") ||
    path === "/settings/receipt" ||
    path.startsWith("/settings/receipt/") ||
    path === "/settings/returns" ||
    path.startsWith("/settings/returns/") ||
    path === "/settings/channels" ||
    path.startsWith("/settings/channels/") ||
    path === "/settings/agents" ||
    path.startsWith("/settings/agents/")
  ) {
    return { permission: SETTINGS_READ };
  }
  return null;
}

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
  security: "SecuritySettings",
  einvoice: "AdvancedEinvoiceSettings",
  barcode: "AdvancedBarcodeSettings",
  plan: "PlanSettings",
  einvoiceReceipts: "EinvoiceReceiptsSettings",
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
  SecuritySettings: () => import("@/pages/settings/redesign/SecuritySettings.jsx"),
  AdvancedEinvoiceSettings: () =>
    import("@/pages/settings/redesign/AdvancedEinvoiceSettings.jsx"),
  AdvancedBarcodeSettings: () =>
    import("@/pages/settings/redesign/AdvancedBarcodeSettings.jsx"),
  PlanSettings: () => import("@/pages/settings/redesign/PlanSettings.jsx"),
  EinvoiceReceiptsSettings: () =>
    import("@/pages/settings/redesign/EinvoiceReceiptsSettings.jsx"),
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
  "/settings/shop/hours": "shop",
  "/settings/shop/branches": "shop",
  "/settings/shop/inventory": "shop",
  "/settings/shop/purchasing": "shop",
  "/settings/shop/catalog": "shop",
  "/settings/shop/policies": "shop",
  "/settings/shop/approvals": "shop",
  "/settings/shop/history": "shop",
  "/settings/shop/advanced": "shop",
  "/settings/staff": "staff",
  "/settings/receipt": "receipt",
  "/settings/returns": "returns",
  "/settings/channels": "channels",
  "/settings/notifications": "notifications",
  "/settings/account": "account",
  "/settings/account/closure": "account",
  "/settings/security": "security",
  "/settings/einvoice": "einvoice",
  "/settings/barcode": "barcode",
  "/settings/plan": "plan",
  "/settings/approvals": "shop",
  "/settings/activity": "shop",
  "/settings/registry": "shop",
  "/settings/einvoice/receipts": "einvoiceReceipts",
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
  const prefixKey = Object.keys(ROUTE_TO_MODULE_KEY)
    .sort((a, b) => b.length - a.length)
    .find((base) => route === base || route?.startsWith(`${base}/`));
  // Branch detail (/settings/shop/branches/:id) is its own module, not the
  // shop branches function page that shares its prefix.
  const key = route?.startsWith("/settings/shop/branches/")
    ? "branch"
    : prefixKey
      ? ROUTE_TO_MODULE_KEY[prefixKey]
      : null;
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
  security: redesignLazyPage(REDESIGN_PAGE_MODULES.security),
  einvoice: redesignLazyPage(REDESIGN_PAGE_MODULES.einvoice),
  barcode: redesignLazyPage(REDESIGN_PAGE_MODULES.barcode),
  plan: redesignLazyPage(REDESIGN_PAGE_MODULES.plan),
  einvoiceReceipts: redesignLazyPage(REDESIGN_PAGE_MODULES.einvoiceReceipts),
};

/** Every new route the redesign owns. */
export const REDESIGN_ROUTES = [
  "/settings/shop",
  "/settings/shop/hours",
  "/settings/shop/branches",
  "/settings/shop/branches/:branchId",
  "/settings/shop/inventory",
  "/settings/shop/purchasing",
  "/settings/shop/catalog",
  "/settings/shop/policies",
  "/settings/shop/approvals",
  "/settings/shop/history",
  "/settings/shop/advanced",
  "/settings/staff",
  "/settings/staff/pin",
  "/settings/staff/permissions",
  "/settings/staff/shift-cash",
  "/settings/staff/policy",
  "/settings/receipt",
  "/settings/receipt/tax",
  "/settings/receipt/payments",
  "/settings/returns",
  "/settings/returns/discounts",
  "/settings/returns/pricing",
  "/settings/returns/deposit",
  "/settings/channels",
  "/settings/channels/messenger-profile",
  "/settings/channels/whatsapp-templates",
  "/settings/channels/manual-connect",
  "/settings/channels/:channel",
  "/settings/notifications",
  "/settings/notifications/events",
  "/settings/notifications/delivery",
  "/settings/notifications/sounds",
  "/settings/notifications/quiet-hours",
  "/settings/notifications/test",
  "/settings/account",
  "/settings/account/closure",
  "/settings/security",
  "/settings/security/password",
  "/settings/security/two-factor",
  "/settings/security/screen-lock",
  "/settings/security/devices",
  "/settings/security/email",
  "/settings/security/policies",
  "/settings/security/privacy",
  "/settings/plan",
  "/settings/einvoice",
  "/settings/einvoice/identity",
  "/settings/einvoice/defaults",
  "/settings/einvoice/receipts",
  "/settings/barcode",
  "/settings/barcode/devices",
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
  // Retired addresses land on the independent function pages (2026-12-16).
  { from: "/settings/all", to: "/settings/registry" },
  { from: "/settings/advanced/activity", to: "/settings/activity" },
  { from: "/settings/shop/approvals", to: "/settings/approvals" },
  { from: "/settings/shop/history", to: "/settings/activity" },
  { from: "/settings/shop/advanced", to: "/settings/registry" },
  { from: "/settings/advanced/billing", to: "/settings/plan" },
  { from: "/settings/advanced/billing/invoices", to: "/settings/plan" },
  { from: "/settings/advanced/billing/renewal", to: "/settings/plan" },
  { from: "/settings/advanced/einvoice", to: "/settings/einvoice" },
  { from: "/settings/advanced/einvoice/identity", to: "/settings/einvoice/identity" },
  { from: "/settings/advanced/einvoice/defaults", to: "/settings/einvoice/defaults" },
  { from: "/settings/advanced/einvoice/receipts", to: "/settings/einvoice/receipts" },
  { from: "/settings/advanced/barcode", to: "/settings/barcode" },
  { from: "/settings/advanced/barcode/devices", to: "/settings/barcode/devices" },
  { from: "/settings/plans", to: "/settings/plan?tab=compare" },
  { from: "/settings/plans/compare", to: "/settings/plan?tab=compare" },
  { from: "/settings/plans/request", to: "/settings/plan?tab=compare" },
  { from: "/settings/billing/plans", to: "/settings/plan?tab=compare" },
  { from: "/settings/profile", to: "/settings/account" },
  { from: "/settings/workspace", to: "/settings/shop" },
  { from: "/settings/workspace/:section", to: "/settings/shop" },
  { from: "/settings/team", to: "/settings/staff" },
  { from: "/settings/team/:section", to: "/settings/staff" },
  { from: "/settings/team/members", to: "/settings/staff" },
  { from: "/settings/members", to: "/settings/staff" },
  { from: "/settings/locations", to: "/settings/shop/branches" },
  { from: "/settings/locations/:page", to: "/settings/shop/branches" },
  { from: "/settings/locations/all-branches", to: "/settings/shop/branches" },
  // Security lives in its own area (378): every old address for it —
  // including this branch's first account/* draft — lands there.
  { from: "/settings/account/security", to: "/settings/security" },
  { from: "/settings/account/devices", to: "/settings/security/devices" },
  { from: "/settings/account/email", to: "/settings/security/email" },
  { from: "/settings/account/security-policies", to: "/settings/security/policies" },
  { from: "/settings/account/privacy", to: "/settings/security/privacy" },
  { from: "/settings/email", to: "/settings/security/email" },
  { from: "/settings/login", to: "/settings/security/devices" },
  { from: "/settings/billing", to: "/settings/plan" },
  { from: "/settings/billing/invoices", to: "/settings/plan" },
  { from: "/settings/billing/renewal", to: "/settings/plan" },
  { from: "/settings/billing/:page", to: "/settings/plan" },
  { from: "/settings/usage", to: "/settings/agents" },
  { from: "/settings/ai", to: "/settings/agents" },
  { from: "/settings/policies", to: "/settings/returns" },
  { from: "/settings/pos", to: "/settings/staff" },
  { from: "/settings/pos/pos-settings", to: "/settings/staff" },
  { from: "/settings/pos/registers-and-devices", to: "/settings/barcode/devices" },
  { from: "/settings/pos/devices", to: "/settings/barcode/devices" },
  { from: "/settings/pos/collection-methods", to: "/settings/receipt/payments" },
  { from: "/settings/pos/shifts", to: "/settings/staff/shift-cash" },
  { from: "/settings/pos/cash-movement", to: "/settings/staff/shift-cash" },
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
  { from: "/settings/store/working-hours", to: "/settings/shop/hours" },
  { from: "/settings/store/:page", to: "/settings/shop" },
];

/**
 * The full redesign route objects. `pages` is the page-component map (the lazy pages
 * in App.jsx, stubs in tests): { shop, branch, staff, receipt, returns, channels,
 * notifications, account, security, advanced: { einvoice, barcode, billing } }.
 * Channels/notifications/security split one function per page
 * (2026-12-16): each sub-route passes its `section` to the area page.
 *
 * The einvoice receipts queue is the one exception to the einvoice redirect: it stays
 * alive but unlisted, rendering the old section page. It is registered BEFORE the
 * :page redirect so static-beats-param ranking serves it.
 */
export function redesignRouteObjects(pages) {
  const page = (component, props) => React.createElement(component, props);
  const redirect = (to) => React.createElement(Navigate, { to, replace: true });
  return [
    ...SETTINGS_REDESIGN_REDIRECTS.map(({ from, to }) => ({
      path: from,
      element: redirect(to),
    })),
    { path: "/settings/shop", element: page(pages.shop, { page: "general" }) },
    { path: "/settings/shop/hours", element: page(pages.shop, { page: "hours" }) },
    { path: "/settings/shop/branches", element: page(pages.shop, { page: "branches" }) },
    { path: "/settings/shop/branches/:branchId", element: page(pages.branch) },
    { path: "/settings/shop/inventory", element: page(pages.shop, { page: "inventory" }) },
    { path: "/settings/shop/purchasing", element: page(pages.shop, { page: "purchasing" }) },
    { path: "/settings/shop/catalog", element: page(pages.shop, { page: "catalog" }) },
    { path: "/settings/shop/policies", element: page(pages.shop, { page: "policies" }) },
    { path: "/settings/shop/approvals", element: page(pages.shop, { page: "approvals" }) },
    { path: "/settings/shop/history", element: page(pages.shop, { page: "history" }) },
    { path: "/settings/shop/advanced", element: page(pages.shop, { page: "advanced" }) },
    { path: "/settings/staff", element: page(pages.staff) },
    { path: "/settings/staff/pin", element: page(pages.staff, { page: "pin" }) },
    { path: "/settings/staff/permissions", element: page(pages.staff, { page: "permissions" }) },
    { path: "/settings/staff/shift-cash", element: page(pages.staff, { page: "shift-cash" }) },
    { path: "/settings/staff/policy", element: page(pages.staff, { page: "policy" }) },
    { path: "/settings/receipt", element: page(pages.receipt) },
    { path: "/settings/receipt/tax", element: page(pages.receipt, { page: "tax" }) },
    { path: "/settings/receipt/payments", element: page(pages.receipt, { page: "payments" }) },
    { path: "/settings/returns", element: page(pages.returns) },
    { path: "/settings/returns/discounts", element: page(pages.returns, { page: "discounts" }) },
    { path: "/settings/returns/pricing", element: page(pages.returns, { page: "pricing" }) },
    { path: "/settings/returns/deposit", element: page(pages.returns, { page: "deposit" }) },
    { path: "/settings/channels", element: page(pages.channels) },
    { path: "/settings/channels/messenger-profile", element: page(pages.channels, { section: "messenger" }) },
    { path: "/settings/channels/whatsapp-templates", element: page(pages.channels, { section: "whatsapp-templates" }) },
    { path: "/settings/channels/manual-connect", element: page(pages.channels, { section: "manual" }) },
    { path: "/settings/channels/:channel", element: page(pages.channels) },
    { path: "/settings/notifications", element: page(pages.notifications) },
    { path: "/settings/notifications/events", element: page(pages.notifications, { section: "events" }) },
    { path: "/settings/notifications/delivery", element: page(pages.notifications, { section: "delivery" }) },
    { path: "/settings/notifications/sounds", element: page(pages.notifications, { section: "sounds" }) },
    { path: "/settings/notifications/quiet-hours", element: page(pages.notifications, { section: "quiet-hours" }) },
    { path: "/settings/notifications/test", element: page(pages.notifications, { section: "test" }) },
    { path: "/settings/account", element: page(pages.account, { page: "profile" }) },
    { path: "/settings/account/closure", element: page(pages.account, { page: "closure" }) },
    { path: "/settings/security", element: page(pages.security) },
    { path: "/settings/security/password", element: page(pages.security, { section: "password" }) },
    { path: "/settings/security/two-factor", element: page(pages.security, { section: "two-factor" }) },
    { path: "/settings/security/screen-lock", element: page(pages.security, { section: "screen-lock" }) },
    { path: "/settings/security/devices", element: page(pages.security, { section: "devices" }) },
    { path: "/settings/security/email", element: page(pages.security, { section: "email" }) },
    { path: "/settings/security/policies", element: page(pages.security, { section: "policies" }) },
    { path: "/settings/security/privacy", element: page(pages.security, { section: "privacy" }) },
    { path: "/settings/plan", element: page(pages.plan) },
    { path: "/settings/einvoice", element: page(pages.einvoice) },
    { path: "/settings/einvoice/identity", element: page(pages.einvoice, { page: "identity" }) },
    { path: "/settings/einvoice/defaults", element: page(pages.einvoice, { page: "defaults" }) },
    { path: "/settings/barcode", element: page(pages.barcode) },
    { path: "/settings/barcode/devices", element: page(pages.barcode, { page: "devices" }) },
    { path: "/settings/approvals", element: page(pages.shop, { page: "approvals" }) },
    { path: "/settings/activity", element: page(pages.shop, { page: "history" }) },
    { path: "/settings/registry", element: page(pages.shop, { page: "advanced" }) },
    // The receipts queue stays alive but unlisted — do not redirect it.
    {
      path: "/settings/einvoice/receipts",
      element: page(pages.einvoiceReceipts),
    },
    // Unknown sub-address inside a split area: back to that area's own
    // page (a mistyped /settings/staff/xyz must not dump the owner on
    // the shop page).
    { path: "/settings/staff/*", element: redirect("/settings/staff") },
    { path: "/settings/receipt/*", element: redirect("/settings/receipt") },
    { path: "/settings/returns/*", element: redirect("/settings/returns") },
    { path: "/settings/einvoice/*", element: redirect("/settings/einvoice") },
    { path: "/settings/barcode/*", element: redirect("/settings/barcode") },
    { path: "/settings/advanced/*", element: redirect("/settings/plan") },
    // Unknown settings address: back to the shop page inside the shell,
    // not the global 404 that loses sidebar/search recovery.
    { path: "/settings/*", element: redirect("/settings/shop") },
  ];
}

/** Old plan addresses land on the merged plan page, compare tab,
 * keeping ?plan=&channel= context plan locks pass in. */
export function PlansRedirect() {
  const { search } = useLocation();
  const params = new URLSearchParams(search);
  params.set("tab", "compare");
  return React.createElement(Navigate, { to: `/settings/plan?${params.toString()}`, replace: true });
}
