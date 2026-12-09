import React, { useCallback, useEffect, useState } from "react";
import { PageHeader } from "@/components/dashboard/ui";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import MetricCard from "@/components/analytics/MetricCard";
import { ANALYTICS_PERIODS, fetchAnalyticsCards } from "@/lib/analyticsApi";
import { isWorkspaceUnavailableError } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * صفحة التحليلات: ٧ كروت بلغة بسيطة، الإجابة بالكلام الأول، وكل رقم
 * معاه مقارنته وعدد العمليات وتعريفه وحداثته. الأرقام كلها من خدمة
 * المقاييس (GET /analytics/cards) — الصفحة ما بتحسبش ولا بتخترع حاجة،
 * والكرت اللي بياناته مش كفاية بيقول كده وبيعلّم صاحب المحل يسجّل إيه.
 */
export default function Analytics() {
  const t = useT();
  const { lang } = useI18n();
  const [period, setPeriod] = useState("30d");
  const [state, setState] = useState({ status: "loading", data: null, error: "" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setState((s) => ({ status: "loading", data: s.data, error: "" }));
    fetchAnalyticsCards(period, lang)
      .then((data) => alive && setState({ status: "ready", data, error: "" }))
      .catch((error) => {
        if (!alive) return;
        if (isWorkspaceUnavailableError(error)) {
          setState({ status: "workspace-unavailable", data: null, error: "" });
        } else {
          setState({ status: "error", data: null, error: error?.message || "" });
        }
      });
    return () => { alive = false; };
  }, [period, lang, attempt]);

  const retry = useCallback(() => setAttempt((a) => a + 1), []);

  if (state.status === "workspace-unavailable") {
    return <WorkspaceUnavailableNotice onRetry={retry} />;
  }

  // ٧ كروت: صافي المبيعات كرت عريض (عمودين) فالشبكة بتتملي بالكامل
  // (md صفوف ٢/٢/٢/٢ وxl ‏٤+٤) من غير أعمدة فاضية في آخر صف.
  const periodLabel = t(`analytics.period.${period}`, period);

  return (
    <div className="space-y-5 animate-fade-in text-foreground">
      <PageHeader title={t("analytics.title")} subtitle={t("analytics.subtitle")} />

      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("analytics.period.label")}>
        {ANALYTICS_PERIODS.map((p) => (
          <button key={p} type="button" aria-pressed={period === p}
            onClick={() => setPeriod(p)}
            className={cn(
              "min-h-[40px] rounded-xl px-3.5 py-2 text-[13px] font-semibold transition-colors",
              period === p
                ? "bg-primary text-primary-foreground shadow-xs"
                : "border border-border bg-card text-muted-foreground hover:text-foreground",
            )}>
            {t(`analytics.period.${p}`, p)}
          </button>
        ))}
      </div>

      {state.status === "error" ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-border bg-card p-4 text-[13px] text-muted-foreground">
          <span>{t("analytics.error")}</span>
          <button type="button" onClick={retry} className="font-semibold text-primary underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : state.status === "loading" && !state.data ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4" aria-busy="true">
          {[0, 1, 2, 3, 4, 5, 6].map((i) => (
            <div key={i} aria-hidden="true"
              className={cn("h-[200px] animate-pulse rounded-2xl border border-border bg-card",
                i === 0 && "md:col-span-2")} />
          ))}
          <span className="sr-only">{t("common.loading", "Loading…")}</span>
        </div>
      ) : (
        <div className={cn("grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4",
          state.status === "loading" && "opacity-60")}>
          {state.data.cards.map(({ metric, chart }) => (
            <MetricCard key={metric.id} metric={metric} chart={chart} periodLabel={periodLabel}
              className={metric.id === "net_sales" ? "md:col-span-2" : undefined} />
          ))}
        </div>
      )}
    </div>
  );
}
