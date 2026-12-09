import { useEffect, useState } from "react";
import { apiCached, peekCache } from "@/lib/api";

/**
 * Sidebar badges only (unread conversations, low+out stock).
 *
 * The sidebar used to call useSalesStats() for these two numbers, which
 * fired /analytics/dashboard + /analytics/overview?days=30 and then,
 * serially, a previous-window overview — on EVERY dashboard route,
 * competing with the page's own data (an analytics hard load paid three
 * dashboard-analytics requests it never reads). Both badge numbers live
 * on /analytics/dashboard alone, so that is the only read here, and it
 * is deferred to idle time when uncached: badges must never compete
 * with the page the owner actually opened. On /dashboard the same
 * apiCached key is already warmed by prefetchDashboard, so the badges
 * paint from cache with no extra request.
 */
export default function useSidebarBadges() {
  const [badges, setBadges] = useState({ unread: null, stockIssues: null });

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
    const cached = peekCache("/analytics/dashboard");
    if (cached) {
      apply(cached);
      return () => {
        alive = false;
      };
    }
    const load = () => {
      apiCached("/analytics/dashboard").then(apply).catch(() => {});
    };
    let idleId = null;
    let timer = null;
    if (typeof window !== "undefined" && typeof window.requestIdleCallback === "function") {
      idleId = window.requestIdleCallback(load, { timeout: 2000 });
    } else {
      timer = setTimeout(load, 600);
    }
    return () => {
      alive = false;
      if (idleId != null && typeof window !== "undefined") window.cancelIdleCallback?.(idleId);
      if (timer != null) clearTimeout(timer);
    };
  }, []);

  return badges;
}
