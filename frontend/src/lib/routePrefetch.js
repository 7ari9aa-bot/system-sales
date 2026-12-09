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
 * Settings routes are deliberately absent: that tree is owned by the
 * settings redesign and its pages load through its own registry.
 */
import { getTokens, prefetchAnalytics } from "@/lib/api";

const ROUTE_LOADERS = [
  ["/dashboard", () => import("@/pages/Home")],
  ["/inbox", () => import("@/pages/Inbox")],
  ["/instagram", () => import("@/pages/instagram/InstagramLayout")],
  ["/facebook", () => import("@/pages/facebook/FacebookLayout")],
  ["/customers", () => import("@/pages/Customers")],
  ["/notifications", () => import("@/pages/Notifications")],
  ["/cashier", () => import("@/cashier/CashierApp")],
  ["/sales-assistant", () => import("@/pages/SalesAssistant")],
  ["/analytics", () => import("@/pages/Analytics")],
  ["/website", () => import("@/pages/Websites")],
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
  entry[1]().catch(() => started.delete(path));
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
 * After the dashboard settles, warm the two most-visited heavy routes in
 * idle time so the first sidebar tap is instant even without hover intent.
 * Once per session, never on save-data/slow connections.
 */
export function scheduleIdlePrefetch() {
  if (idleScheduled || typeof window === "undefined") return;
  idleScheduled = true;
  const run = () => {
    prefetchRoute("/inbox");
    prefetchRoute("/cashier/pos");
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 4000 });
  } else {
    window.setTimeout(run, 2500);
  }
}
