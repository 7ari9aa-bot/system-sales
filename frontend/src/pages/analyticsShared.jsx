import React, { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { MessageCircle } from "lucide-react";
import { ANALYTICS_PERIODS, fetchAnalytics } from "@/lib/analyticsApi";
import { isWorkspaceUnavailableError } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { DsButton, DsInput, FilterBar } from "@/components/ds";
import "@/components/ds/ds.css";
import { fmtCount, fmtMoney, fmtPct, num } from "@/components/analytics/dense";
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

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
function parseDay(v) {
  if (!DATE_RE.test(v || "")) return null;
  const d = new Date(`${v}T00:00:00Z`);
  return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== v ? null : d;
}
export function todayStr(now = new Date()) {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}
/** Mirror backend resolve_window custom rules + no future days (a future
 * range returns honest-looking zeros for days that have not happened). */
export function customRangeError(since, until, today = todayStr()) {
  if (!since || !until) return "incomplete";
  const a = parseDay(since); const b = parseDay(until);
  if (!a || !b) return "invalid";
  if (b < a) return "order";
  if ((b - a) / 86400000 > 365) return "tooLong";
  if (until > today) return "future";
  return null;
}

export function usePeriodState() {
  const [params, setParams] = useSearchParams();
  const period = ANALYTICS_PERIODS.includes(params.get("period"))
    ? params.get("period") : "7d";
  const custom = { since: params.get("since") || "", until: params.get("until") || "" };
  const setPeriod = useCallback((next, nextCustom) => {
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      p.set("period", next);
      if (next === "custom" && !customRangeError(nextCustom?.since, nextCustom?.until)) {
        p.set("since", nextCustom.since);
        p.set("until", nextCustom.until);
      } else if (next === "custom") {
        // Never write an invalid range to the URL: it would fetch, fail,
        // and relabel the previous period's data as this custom range.
        p.delete("since"); p.delete("until");
      }
      return p;
    }, { replace: true });
  }, [setParams]);
  return { period, custom, setPeriod, params, setParams };
}

export function useAnalytics(period, custom) {
  const { lang } = useI18n();
  const [state, setState] = useState({ status: "loading", data: null, error: "", dataPeriod: null });
  const [attempt, setAttempt] = useState(0);
  const customKey = period === "custom" ? `${custom.since}|${custom.until}` : "";
  useEffect(() => {
    if (period === "custom" && customRangeError(custom.since, custom.until)) {
      // Invalid/incomplete custom range: do not fetch (backend 422s or
      // future zeros mislead); on-screen data keeps its own period label.
      setState((s) => ({ ...s, status: s.data ? "ready" : "loading", error: "", stale: Boolean(s.data) }));
      return undefined;
    }
    let alive = true;
    setState((s) => ({ ...s, status: "loading", error: "", stale: Boolean(s.data) }));
    fetchAnalytics(period, lang, custom)
      .then((data) => alive && setState({ status: "ready", data, error: "", stale: false,
        dataPeriod: { period, custom: { ...custom } } }))
      .catch((error) => {
        if (!alive) return;
        setState((s) => isWorkspaceUnavailableError(error)
          ? { status: "workspace-unavailable", data: null, error: "", stale: false, dataPeriod: null }
          : { ...s, status: "error", error: error?.message || "", stale: Boolean(s.data) });
      });
    return () => { alive = false; };
  }, [period, lang, attempt, customKey]);
  const retry = useCallback(() => setAttempt((a) => a + 1), []);
  return { ...state, retry, lang };
}

/** Layer 0 filter bar: period segmented + comparison stated once + freshness. */
export function PeriodBar({ period, custom, setPeriod, data, askHref, bare = false }) {
  const t = useT();
  const { lang } = useI18n();
  const [draft, setDraft] = useState(custom);
  useEffect(() => setDraft(custom), [custom.since, custom.until]);
  const draftError = period === "custom" ? customRangeError(draft.since, draft.until) : null;
  const comparisonCode = data?.comparison?.code || (period === "today" ? "same_weekday" : "previous_period");
  const fresh = freshnessLabel(data?.freshness, t, lang, data?.timezone);
  return (
    <div className={bare ? "" : "sticky top-0 z-20 -mx-1 bg-[hsl(var(--background))] px-1 py-2"}>
      <FilterBar
        ariaLabel={t("analytics.period.label", "الفترة")}
        actions={askHref ? (
          <Link to={askHref} className="ds-btn ds-btn--secondary ds-btn--sm">
            <MessageCircle className="h-4 w-4" aria-hidden="true" />
            {t("analytics.detail.ask", "اسأل المساعد عن هذا الرقم")}
          </Link>
        ) : undefined}
      >
        <div className="flex flex-wrap gap-1" role="group" aria-label={t("analytics.period.label", "الفترة")}>
          {ANALYTICS_PERIODS.map((p) => (
            <DsButton key={p} size="sm" variant={period === p ? "primary" : "secondary"}
              aria-pressed={period === p} onClick={() => setPeriod(p, draft)}>
              {t(`analytics.period.${p}`, p)}
            </DsButton>
          ))}
        </div>
        {period === "custom" ? (
          <span className="flex flex-wrap items-center gap-3 text-[12.5px]">
            <label className="flex items-center gap-1.5">{t("analytics.period.customFrom", "من")}
              <DsInput type="date" value={draft.since} max={draft.until || todayStr()} aria-invalid={Boolean(draftError)}
                onChange={(e) => setDraft({ ...draft, since: e.target.value })}
                style={{ width: "auto" }} className="tabular-nums" />
            </label>
            <label className="flex items-center gap-1.5">{t("analytics.period.customTo", "لحد")}
              <DsInput type="date" value={draft.until} min={draft.since || undefined} max={todayStr()} aria-invalid={Boolean(draftError)}
                onChange={(e) => setDraft({ ...draft, until: e.target.value })}
                style={{ width: "auto" }} className="tabular-nums" />
            </label>
            <DsButton size="sm" disabled={Boolean(draftError)}
              onClick={() => setPeriod("custom", draft)}>
              {t("analytics.period.customApply", "اعرض")}
            </DsButton>
            {draftError && draftError !== "incomplete" ? (
              <span role="alert" className="text-[var(--ds-danger)]">
                {t(`analytics.period.customError.${draftError}`)}
              </span>
            ) : null}
          </span>
        ) : null}
        <span className="text-[12px] tabular-nums text-[var(--ds-ink-muted)]">
          {t(`analytics.comparison.${comparisonCode}`, "")}
          {fresh ? <> · {fresh}</> : null}
        </span>
      </FilterBar>
    </div>
  );
}


export function periodLabel(period, t) {
  return t(`analytics.period.${period}`, period);
}

export { fmtCount, fmtMoney, fmtPct, num };
