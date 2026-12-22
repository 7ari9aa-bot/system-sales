/**
 * Prefetch-on-intent for the main nav routes (site-speed round, 2026-12-08).
 *
 * Every dashboard page is a lazy chunk. Without prefetch, the chunk download
 * only starts on click, so navigation waits a network round trip (worst on
 * Egyptian/Saudi mobile) with the shell replaced by the root fallback.
 * Hover/focus (desktop) and touchstart (mobile, where hover does not exist)
 * fire the SAME dynamic import App.jsx uses, so the chunk is already in the
 * module cache when the click lands. Specifiers must stay identical to
 * App.jsx's lazy() calls or Vite emits a second copy of the page.
 *
 * Settings routes warm the whole closure on intent (loading-review2):
 * the layout chunk + the specific page chunk. They were absent, so the
 * first tap on Settings paid layout -> page -> data serially while
 * every other nav route was already warm.
 */
import { getTokens, prefetchAnalytics } from "@/lib/api";

/**
 * Settings closure: layout chunk (same specifier as App.jsx's lazy)
 * plus the page chunk for the exact address. Redesign pages resolve
 * through their own registry (preloadRedesignRoute shares the load
 * promise with the click); agents is an App.jsx lazy page.
 * "/settings" itself lands on /settings/shop.
 */
function loadSettingsClosure(path) {
  const layout = import("@/components/settings/redesign/SettingsRedesignLayout");
  const target = !path || path === "/settings" ? "/settings/shop" : path;
  let page;
  if (target === "/settings/agents") {
    page = import("@/pages/settings/AgentSettings");
  } else {
    page = import("@/components/settings/redesign/settingsRedesignRoutes").then(
      ({ preloadRedesignRoute }) =>
        preloadRedesignRoute(target) ?? preloadRedesignRoute("/settings/shop"),
    );
  }
  return Promise.all([layout, page]);
}

const ROUTE_LOADERS = [
  ["/dashboard", () => import("@/pages/Home")],
  ["/inbox", () => import("@/pages/Inbox")],
  ["/instagram", () => import("@/pages/instagram/InstagramLayout")],
  ["/facebook", () => import("@/pages/facebook/FacebookLayout")],
  ["/customers/account", () => import("@/pages/CustomerAccount")],
  ["/customers", () => import("@/pages/Customers")],
  ["/orders", () => import("@/pages/Orders")],
  ["/notifications", () => import("@/pages/Notifications")],
  ["/cashier", () => import("@/cashier/CashierApp")],
  ["/sales-assistant", () => import("@/pages/SalesAssistant")],
  ["/analytics", () => import("@/pages/Analytics")],
  ["/website", () => import("@/pages/Websites")],
  ["/settings", (path) => loadSettingsClosure(path)],
];

const started = new Set();

/** Metered/slow connections keep their bandwidth: no speculative downloads. */
export function connectionAllowsPrefetch() {
  if (typeof navigator === "undefined") return false;
  const conn = navigator.connection;
  if (!conn) return true;
  if (conn.saveData) return false;
  return conn.effectiveType !== "slow-2g" && conn.effectiveType !== "2g";
}

export function prefetchRoute(path) {
  if (!path || started.has(path) || !connectionAllowsPrefetch()) return;
  const entry = ROUTE_LOADERS.find(
    ([prefix]) => path === prefix || path.startsWith(`${prefix}/`),
  );
  if (!entry) return;
  started.add(path);
  // A failed prefetch is not a user-visible error: the real navigation
  // retries the import and surfaces any failure there.
  entry[1](path).catch(() => started.delete(path));
  // Analytics data warms alongside its chunk on intent: the cards
  // request is the slow part of that navigation, not the 12KB chunk.
  if (entry[0] === "/analytics" && getTokens()) prefetchAnalytics();
}

/** Props to spread on a nav link: intent signals on desktop and mobile. */
export function prefetchHandlers(path) {
  const fire = () => prefetchRoute(path);
  return { onMouseEnter: fire, onFocus: fire, onTouchStart: fire };
}

let idleScheduled = false;

/**
 * Idle speculation is stricter than intent (loading-review2): intent is
 * the owner about to tap; idle is a guess. The inbox chunk (~125KB
 * gzip with its closure) used to download on every dashboard session
 * whether or not messages were ever opened. Idle now warms only the
 * cashier (the till is the default next surface for a shop) and only
 * on an explicitly fast connection — unknown/3g/metered get nothing.
 */
export function connectionAllowsIdlePrefetch() {
  if (typeof navigator === "undefined") return false;
  const conn = navigator.connection;
  if (!conn || conn.saveData) return false;
  return conn.effectiveType === "4g";
}

export function scheduleIdlePrefetch() {
  if (idleScheduled || typeof window === "undefined") return;
  idleScheduled = true;
  const run = () => {
    if (connectionAllowsIdlePrefetch()) prefetchRoute("/cashier/pos");
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 4000 });
  } else {
    window.setTimeout(run, 2500);
  }
}
