import React, { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { MessageCircle } from "lucide-react";
import { ANALYTICS_PERIODS, fetchAnalytics } from "@/lib/analyticsApi";
import { isWorkspaceUnavailableError } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { channelLabel, fmtCount, fmtMoney, fmtPct, num, weekdayLabel } from "@/components/analytics/dense";
import { freshnessLabel } from "@/components/analytics/MetricCard";

/** The 9 detail metrics: one template, slug -> governed envelope id. */
export const DETAIL_METRICS = [
  { slug: "net-sales", env: "net_sales", ask: "analytics.card.net_sales.ask" },
  { slug: "profit", env: "gross_margin", ask: "analytics.card.gross_profit.ask" },
  { slug: "orders-aov", env: "orders_count", ask: "analytics.card.orders_aov.ask" },
  { slug: "returns", env: "return_rate", ask: "analytics.card.returns.ask" },
  { slug: "channels", env: "channel_sales", ask: "analytics.card.channel_split.ask" },
  { slug: "products", env: "best_sellers", ask: "analytics.card.gross_profit.ask" },
  { slug: "dead-stock", env: "dead_stock", ask: "analytics.card.sell_through.ask" },
  { slug: "size-colour", env: "size_curve", ask: "analytics.card.size_colour_mover.ask" },
  { slug: "busy-hours", env: "busy_hours", ask: "analytics.card.orders_aov.ask" },
];

export function usePeriodState() {
  const [params, setParams] = useSearchParams();
  const period = ANALYTICS_PERIODS.includes(params.get("period"))
    ? params.get("period") : "7d";
  const custom = { since: params.get("since") || "", until: params.get("until") || "" };
  const setPeriod = useCallback((next, nextCustom) => {
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      p.set("period", next);
      if (next === "custom" && nextCustom?.since && nextCustom?.until) {
        p.set("since", nextCustom.since);
        p.set("until", nextCustom.until);
      }
      return p;
    }, { replace: true });
  }, [setParams]);
  return { period, custom, setPeriod, params, setParams };
}

export function useAnalytics(period, custom) {
  const { lang } = useI18n();
  const [state, setState] = useState({ status: "loading", data: null, error: "" });
  const [attempt, setAttempt] = useState(0);
  const customKey = period === "custom" ? `${custom.since}|${custom.until}` : "";
  useEffect(() => {
    if (period === "custom" && (!custom.since || !custom.until)) {
      setState((s) => ({ status: s.data ? "ready" : "loading", data: s.data, error: "" }));
      return undefined;
    }
    let alive = true;
    setState((s) => ({ status: "loading", data: s.data, error: "" }));
    fetchAnalytics(period, lang, custom)
      .then((data) => alive && setState({ status: "ready", data, error: "" }))
      .catch((error) => {
        if (!alive) return;
        setState(isWorkspaceUnavailableError(error)
          ? { status: "workspace-unavailable", data: null, error: "" }
          : { status: "error", data: null, error: error?.message || "" });
      });
    return () => { alive = false; };
  }, [period, lang, attempt, customKey]);
  const retry = useCallback(() => setAttempt((a) => a + 1), []);
  return { ...state, retry, lang };
}

/** Layer 0 filter bar: period segmented + comparison stated once + freshness. */
export function PeriodBar({ period, custom, setPeriod, data, askHref }) {
  const t = useT();
  const { lang } = useI18n();
  const [draft, setDraft] = useState(custom);
  useEffect(() => setDraft(custom), [custom.since, custom.until]);
  const comparisonCode = data?.comparison?.code || (period === "today" ? "same_weekday" : "previous_period");
  const fresh = freshnessLabel(data?.freshness, t, lang);
  return (
    <div className="sticky top-0 z-20 -mx-1 bg-background/95 px-1 py-2 backdrop-blur">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1" role="group" aria-label={t("analytics.period.label", "الفترة")}>
          {ANALYTICS_PERIODS.map((p) => (
            <button key={p} type="button" aria-pressed={period === p}
              onClick={() => setPeriod(p, draft)}
              className={cn("min-h-[38px] rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-colors",
                period === p
                  ? "bg-primary text-primary-foreground"
                  : "border border-border bg-card text-muted-foreground hover:text-foreground")}>
              {t(`analytics.period.${p}`, p)}
            </button>
          ))}
        </div>
        {period === "custom" ? (
          <span className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
            <label>{t("analytics.period.customFrom", "من")}
              <input type="date" value={draft.since} max={draft.until || undefined}
                onChange={(e) => setDraft({ ...draft, since: e.target.value })}
                className="ms-1 rounded-lg border border-border bg-card px-2 py-1.5 tabular-nums" />
            </label>
            <label>{t("analytics.period.customTo", "لحد")}
              <input type="date" value={draft.until} min={draft.since || undefined}
                onChange={(e) => setDraft({ ...draft, until: e.target.value })}
                className="ms-1 rounded-lg border border-border bg-card px-2 py-1.5 tabular-nums" />
            </label>
            <button type="button" disabled={!draft.since || !draft.until}
              onClick={() => setPeriod("custom", draft)}
              className="min-h-[38px] rounded-lg bg-primary px-3 font-semibold text-primary-foreground disabled:opacity-50">
              {t("analytics.period.customApply", "اعرض")}
            </button>
          </span>
        ) : null}
        <span className="text-[12px] text-muted-foreground">
          {t(`analytics.comparison.${comparisonCode}`, "")}
          {fresh ? <> · {fresh}</> : null}
        </span>
        {askHref ? (
          <Link to={askHref}
            className="ms-auto inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-[12.5px] font-semibold text-primary hover:underline">
            <MessageCircle className="h-4 w-4" aria-hidden="true" />
            {t("analytics.detail.ask", "اسأل المساعد عن الرقم ده")}
          </Link>
        ) : null}
      </div>
    </div>
  );
}

export function insightText(insight, t, lang) {
  const p = insight.params || {};
  const params = { ...p };
  if (p.delta != null) params.delta = fmtMoney(Math.abs(num(p.delta) ?? 0));
  if (p.value != null) params.value = fmtMoney(p.value);
  if (p.channel) params.channel = channelLabel(p.channel, lang);
  if (p.direction) params.direction = t(`analytics.answer.${p.direction}`, p.direction);
  if (insight.code === "busy_peak") {
    params.when = `${weekdayLabel(p.weekday, lang)} ${p.hour}:00`;
  }
  if (p.units != null) params.units = fmtCount(p.units);
  return t(`analytics.insight.${insight.code}`, { ...params, _fallback: insight.code });
}

export function periodLabel(period, t) {
  return t(`analytics.period.${period}`, period);
}

export { fmtCount, fmtMoney, fmtPct, num };
