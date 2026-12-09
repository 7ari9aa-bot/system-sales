import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { apiCached, getWorkspaceScope, peekCache, subscribeCache } from "@/lib/api";

const BADGES_PATH = "/analytics/dashboard";
/** Badges are ambient, not live: a minute is fresh enough, and the
 *  read is the shared apiCached key (30s TTL + SWR), so the interval
 *  mostly revalidates behind the paint instead of blocking anything. */
export const BADGES_REFRESH_MS = 60_000;

/**
 * Sidebar badges only (unread conversations, low+out stock).
 *
 * The sidebar used to call useSalesStats() for these two numbers, which
 * fired /analytics/dashboard + /analytics/overview?days=30 and then,
 * serially, a previous-window overview — on EVERY dashboard route,
 * competing with the page's own data (an analytics hard load paid three
 * dashboard-analytics requests it never reads). Both badge numbers live
 * on /analytics/dashboard alone, so that is the only read here.
 *
 * Loading-review2: the first version read ONCE on mount (idle, or from
 * cache) and never again — badges froze at first paint, and after an
 * app switch they kept the previous app's numbers (the cache was
 * cleared, nothing re-read). They now refresh on: scope change (reset
 * first, never show the other app's counts), navigation, window
 * focus / tab visible, a 60s interval, and any cache revalidation of
 * the shared key (subscribeCache — SWR landing behind the paint).
 */
export default function useSidebarBadges() {
  const [badges, setBadges] = useState({ unread: null, stockIssues: null });
  const { pathname } = useLocation();
  const scopeKey = () => {
    const { workspaceId, locationId } = getWorkspaceScope();
    return `${workspaceId ?? ""}:${locationId ?? ""}`;
  };
  const scopeRef = useRef(scopeKey());

  useEffect(() => {
    let alive = true;
    const apply = (dash) => {
      if (!alive || !dash) return;
      const low = dash.low_stock_count ?? null;
      const out = dash.out_of_stock_count ?? null;
      setBadges({
        unread: dash.conversations?.unread ?? null,
        stockIssues: low == null || out == null ? null : low + out,
      });
    };
    const load = () => {
      apiCached(BADGES_PATH).then(apply).catch(() => {});
    };
    const unsubscribe = subscribeCache(BADGES_PATH, apply);

    const cached = peekCache(BADGES_PATH);
    let idleId = null;
    let timer = null;
    if (cached) {
      apply(cached);
      load();
    } else if (typeof window !== "undefined" && typeof window.requestIdleCallback === "function") {
      idleId = window.requestIdleCallback(load, { timeout: 2000 });
    } else {
      timer = setTimeout(load, 600);
    }

    const onScopeChanged = () => {
      if (scopeKey() === scopeRef.current) return;
      scopeRef.current = scopeKey();
      setBadges({ unread: null, stockIssues: null });
      load();
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") load();
    };
    window.addEventListener("fihrist:scope-changed", onScopeChanged);
    window.addEventListener("focus", load);
    document.addEventListener("visibilitychange", onVisible);
    const interval = setInterval(load, BADGES_REFRESH_MS);

    return () => {
      alive = false;
      unsubscribe();
      window.removeEventListener("fihrist:scope-changed", onScopeChanged);
      window.removeEventListener("focus", load);
      document.removeEventListener("visibilitychange", onVisible);
      clearInterval(interval);
      if (idleId != null && typeof window !== "undefined") window.cancelIdleCallback?.(idleId);
      if (timer != null) clearTimeout(timer);
    };
  }, [pathname]);

  return badges;
}
