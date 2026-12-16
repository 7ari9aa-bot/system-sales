import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { OVERVIEW_PATH, apiCached, isWorkspaceUnavailableError, peekCache, subscribeCache } from "@/lib/api";
import { setRegionalConfig } from "@/lib/regional";
import { subscribeRealtime } from "@/lib/realtimeHub";

/** نافذة سابقة بنفس الطول، محسوبة من `since`/`until` اللي رجّعهم السيرفر نفسه —
 *  فالمقارنة بتبقى بين نافذتين متطابقتي الطول ومن نفس المرجع الزمني، مش تقدير
 *  من الساعة بتاعة المتصفح. */
function previousWindow(overview) {
  const from = Date.parse(overview?.since ?? "");
  const to = Date.parse(overview?.until ?? "");
  if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) return null;
  const span = to - from;
  const params = new URLSearchParams();
  params.set("since", new Date(from - span).toISOString());
  params.set("until", new Date(from).toISOString());
  if (overview.timezone) params.set("timezone", overview.timezone);
  return `/analytics/overview?${params.toString()}`;
}

/** Fill the calendar days the server omitted (days with no sales have no
 *  row): without this the chart spaces a 3-day gap like a 1-day gap and
 *  the axis lies about time (live 2026-12-11). Pure; rows keep their
 *  values, missing days are honest zeros. */
export function fillDailyTrend(rows) {
  const list = (rows || []).filter((r) => /^\d{4}-\d{2}-\d{2}/.test(String(r?.label ?? "")));
  if (list.length < 2) return rows || [];
  const byDay = new Map(list.map((r) => [String(r.label).slice(0, 10), r]));
  const days = [...byDay.keys()].sort();
  const out = [];
  const cursor = new Date(`${days[0]}T00:00:00Z`);
  const last = new Date(`${days[days.length - 1]}T00:00:00Z`);
  while (cursor <= last) {
    const day = cursor.toISOString().slice(0, 10);
    out.push(byDay.get(day) || { label: day, revenue: 0, orders: 0 });
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return out;
}

function percentDelta(current, previous) {
  const now = Number(current);
  const before = Number(previous);
  if (!Number.isFinite(now) || !Number.isFinite(before) || before === 0) return null;
  return ((now - before) / Math.abs(before)) * 100;
}

/**
 * Return rate for one window, in percent with one decimal: refunded / gross. Null when
 * nothing was sold — a rate over zero sales is not 0%, it does not exist.
 */
export function refundRatePct(gross, refunded) {
  const g = Number(gross);
  const r = Number(refunded);
  if (!Number.isFinite(g) || !Number.isFinite(r) || g <= 0) return null;
  return Math.round((r / g) * 1000) / 10;
}

/** أرقام المبيعات الحقيقية لآخر 30 يومًا من read models السيرفر:
 *  GET /analytics/dashboard للبيانات المساندة وGET /analytics/overview
 *  للمبيعات اليومية، محسوبة حسب المنطقة الزمنية لإعداد المتجر. */
function useSalesStatsInternal(enabled = true) {
  const [dash, setDash] = useState(() => peekCache("/analytics/dashboard") || null);
  const [overviewState, setOverviewState] = useState({ path: null, data: null });
  const [previous, setPrevious] = useState({ path: null, data: null });
  const [overviewFailure, setOverviewFailure] = useState({ path: null, error: "" });
  const [dashboardError, setDashboardError] = useState("");
  const [dashboardAttempt, setDashboardAttempt] = useState(0);
  const [overviewAttempt, setOverviewAttempt] = useState(0);
  // The stored workspace/branch scope was refused by the server (stale scope
  // from a previous account, or a grant that no longer exists). api() already
  // cleared the stored scope; the dashboard must show ONE picker state for
  // this, never the raw 403 on every card — see WorkspaceUnavailableNotice.
  const [workspaceUnavailable, setWorkspaceUnavailable] = useState(false);
  // One stable overview path (see OVERVIEW_PATH in lib/api.js): the server
  // buckets days in the tenant's own zone, so there is no client-side zone
  // to guess — and no second overview request when the dashboard arrives.
  const path = OVERVIEW_PATH;
  const overview = overviewState.path === path ? overviewState.data : null;
  const overviewError = overviewFailure.path === path ? overviewFailure.error : "";
  const currency = overview?.currency || dash?.orders?.currency;

  // The dashboard retry re-fetches BOTH reads: the overview effect
  // depends on overviewAttempt, so bumping only dashboardAttempt would
  // leave the overview spinning forever on a refused scope.
  const retryDashboard = useCallback(() => {
    setDashboardAttempt((attempt) => attempt + 1);
    setOverviewAttempt((attempt) => attempt + 1);
  }, []);
  const retryOverview = useCallback(() => setOverviewAttempt((attempt) => attempt + 1), []);

  useEffect(() => {
    if (enabled && currency) setRegionalConfig({ currency });
  }, [currency, enabled]);

  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    const cached = peekCache("/analytics/dashboard");
    if (cached) setDash(cached);
    setDashboardError("");
    setWorkspaceUnavailable(false);
    apiCached("/analytics/dashboard")
      .then((d) => {
        if (!alive) return;
        setDash(d);
        setDashboardError("");
      })
      .catch((error) => {
        if (!alive) return;
        // A refused scope is not a failed read: the cards must not render
        // the 403 text (or retry it) — the dashboard shows the picker state.
        if (isWorkspaceUnavailableError(error)) {
          setWorkspaceUnavailable(true);
          setDashboardError("");
        } else {
          setDashboardError(error?.message || "Could not load dashboard data");
        }
      });
    // SWR revalidation lands in cache behind us: subscribe or mounted
    // cards keep painting the stale orders/customers until remount
    // (live16: orders 6 -> 2 only after navigation).
    const unsubscribe = subscribeCache("/analytics/dashboard", (d) => alive && setDash(d));
    return () => { alive = false; unsubscribe(); };
  }, [dashboardAttempt, enabled]);

  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    const cached = peekCache(path);
    setOverviewState({ path, data: cached || null });
    setOverviewFailure({ path, error: "" });
    apiCached(path)
      .then((d) => alive && setOverviewState({ path, data: d }))
      .catch((error) => {
        if (!alive) return;
        setOverviewState({ path, data: null });
        if (isWorkspaceUnavailableError(error)) {
          setWorkspaceUnavailable(true);
          setOverviewFailure({ path, error: "" });
        } else {
          setOverviewFailure({ path, error: error?.message || "Could not load sales overview" });
        }
      });
    const unsubscribe = subscribeCache(path, (d) => alive && setOverviewState({ path, data: d }));
    return () => { alive = false; unsubscribe(); };
  }, [path, overviewAttempt, enabled]);

  const prevPath = useMemo(() => (overview ? previousWindow(overview) : null), [overview]);

  useEffect(() => {
    if (!enabled || !prevPath) {
      setPrevious({ path: null, data: null });
      return undefined;
    }
    let alive = true;
    const cached = peekCache(prevPath);
    if (cached) setPrevious({ path: prevPath, data: cached });
    apiCached(prevPath)
      .then((d) => alive && setPrevious({ path: prevPath, data: d }))
      .catch(() => alive && setPrevious({ path: prevPath, data: null }));
    const unsubscribe = subscribeCache(prevPath, (d) => alive && setPrevious({ path: prevPath, data: d }));
    return () => { alive = false; unsubscribe(); };
  }, [prevPath, enabled]);

  // Live numbers: these reads used to run once on mount, so an open
  // dashboard froze until navigation — a sale on another till, a new
  // order, or a customer message never moved a single figure. The hub
  // announces the committed change; re-reading both keys with ttlMs:0
  // lands fresh values in the shared cache, and the subscribeCache
  // listeners above repaint every mounted card from that one read.
  useEffect(() => {
    if (!enabled) return undefined;
    const refresh = () => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      apiCached("/analytics/dashboard", { ttlMs: 0 }).catch(() => {});
      apiCached(path, { ttlMs: 0 }).catch(() => {});
    };
    const unsubscribe = subscribeRealtime(
      ["order.events", "pos_session.events", "message.events", "conversation.events"],
      refresh,
      { onReconnect: refresh },
    );
    const onVisible = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      unsubscribe();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [enabled, path]);

  return useMemo(() => {
    if (workspaceUnavailable) {
      return {
        workspaceUnavailable: true,
        dashboardError: "",
        overviewError: "",
        retryDashboard,
        retryOverview,
      };
    }
    if (!dash) {
      return dashboardError
        ? { dashboardError, retryDashboard, overviewError, retryOverview }
        : null;
    }
    const customers = dash.customers ?? null;
    const before = prevPath && previous.path === prevPath ? previous.data : null;
    const trend = (overview?.daily_series ?? []).map((r) => ({
      label: r.day,
      revenue: Number(r.net_revenue ?? 0),
      orders: r.orders_count ?? 0,
    }));
    return {
      netSales: overview == null ? null : Number(overview.net_revenue ?? 0),
      // The same window's gross and refunded totals, so a rate is never a guess: the
      // Analytics page used to print a hard-coded 2.1% while the till had refunded ~24%.
      grossRevenue: overview == null ? null : Number(overview.gross_revenue ?? 0),
      refundedAmount: overview == null ? null : Number(overview.refunded_amount ?? 0),
      netSalesDelta: before ? percentDelta(overview?.net_revenue, before.net_revenue) : null,
      orders: overview == null ? null : overview.orders_count ?? 0,
      // The server's own net AOV for this window — the card used to
      // recompute a rounded net/orders, so dashboard AOV disagreed with
      // analytics AOV for the same window.
      netAov: overview == null || overview.net_aov == null ? null : Number(overview.net_aov),
      ordersDelta: before ? percentDelta(overview?.orders_count, before.orders_count) : null,
      customers,
      aiOrders: dash.ai_orders_30d ?? null,
      activeProducts: dash.products_active ?? null,
      unread: dash.conversations?.unread ?? null,
      openConversations: dash.conversations?.open ?? null,
      lowStock: dash.low_stock_count ?? null,
      outOfStock: dash.out_of_stock_count ?? null,
      sources: dash.revenue_by_source ?? null,
      trend: fillDailyTrend(trend),
      overviewLoading: overview == null && !overviewError,
      overviewError,
      dashboardError,
      workspaceUnavailable: false,
      retryDashboard,
      retryOverview,
    };
  }, [dash, overview, previous, prevPath, dashboardError, overviewError, workspaceUnavailable, retryDashboard, retryOverview]);
}

const SalesStatsContext = createContext(null);

/** One shared instance for the whole dashboard shell (deep-audit A39):
 *  every card used to own a hook instance, so a retry in one card left the
 *  others showing their error and the same banner rendered three times. */
export function SalesStatsProvider({ children, enabled = true }) {
  const internal = useSalesStatsInternal(enabled);
  const value = enabled ? internal : null;
  return React.createElement(SalesStatsContext.Provider, { value }, children);
}

export default function useSalesStats() {
  const shared = useContext(SalesStatsContext);
  const own = useSalesStatsInternal(!shared);
  return shared ?? own;
}
