import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { OVERVIEW_PATH, apiCached, isWorkspaceUnavailableError, peekCache, subscribeCache } from "@/lib/api";
import { setRegionalConfig } from "@/lib/regional";
import { subscribeRealtime } from "@/lib/realtimeHub";

/** المقارنة بالفترة السابقة تأتي من الخادم داخل حمولة overview نفسها
 *  (مالكها مقياس period_over_period بحدّه الأدنى لعدد الطلبات)، فلا تُحسب
 *  النسبة في المتصفح ولا تُطلب نافذة سابقة ثانية. */
function deltaPct(value) {
  if (value == null) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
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

/** أرقام المبيعات الحقيقية لآخر 30 يومًا من read models السيرفر:
 *  GET /analytics/dashboard للبيانات المساندة وGET /analytics/overview
 *  للمبيعات اليومية، محسوبة حسب المنطقة الزمنية لإعداد المتجر. */
function useSalesStatsInternal(enabled = true) {
  const [dash, setDash] = useState(() => peekCache("/analytics/dashboard") || null);
  const [overviewState, setOverviewState] = useState({ path: null, data: null });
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
      netSalesDelta: deltaPct(overview?.comparison?.net_sales_delta_pct),
      orders: overview == null ? null : overview.orders_count ?? 0,
      // The server's own net AOV for this window — the card used to
      // recompute a rounded net/orders, so dashboard AOV disagreed with
      // analytics AOV for the same window.
      netAov: overview == null || overview.net_aov == null ? null : Number(overview.net_aov),
      ordersDelta: deltaPct(overview?.comparison?.orders_delta_pct),
      customers,
      aiOrders: dash.ai_orders_30d ?? null,
      activeProducts: dash.products_active ?? null,
      unread: dash.conversations?.unread ?? null,
      openConversations: dash.conversations?.open ?? null,
      lowStock: dash.low_stock_count ?? null,
      outOfStock: dash.out_of_stock_count ?? null,
      sources: dash.revenue_by_source ?? null,
      // Numbers come from two payloads (overview + dashboard); the
      // stamp is the OLDER of the two, so it never claims fresher
      // than the stalest figure on screen.
      asOf: [overview?.as_of, dash.as_of].filter(Boolean).sort()[0] ?? null,
      timezone: overview?.timezone ?? dash.timezone ?? null,
      trend: fillDailyTrend(trend),
      overviewLoading: overview == null && !overviewError,
      overviewError,
      dashboardError,
      workspaceUnavailable: false,
      retryDashboard,
      retryOverview,
    };
  }, [dash, overview, dashboardError, overviewError, workspaceUnavailable, retryDashboard, retryOverview]);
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
