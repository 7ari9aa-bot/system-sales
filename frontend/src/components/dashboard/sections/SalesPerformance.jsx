import React, { Suspense, lazy } from "react";

// recharts lives in its own chunk (SalesAreaChart), off the Home chunk.
const SalesAreaChart = lazy(() => import("./SalesAreaChart"));
import { DashSection, DashSkeleton, DASH_FOCUS } from "@/components/dashboard/DashCard";
import { PageState } from "@/components/ds";
import "@/components/ds/ds.css";
import { Link } from "react-router-dom";
import { bucketSources, formatCurrency, formatDayLabel, sourceLabel } from "@/lib/dashboardData";
import { useI18n } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";
import { useT } from "@/lib/i18n";

function ChartTooltip({ active, payload, t }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-[var(--ds-line)] bg-[var(--ds-surface-raised)] px-3 py-2.5 text-[var(--ds-ink)] shadow-[var(--ds-shadow-float)]">
      <div className="mb-1 text-[12px] text-[var(--ds-ink-muted)]">{formatDayLabel(payload[0]?.payload?.label)}</div>
      <div className="space-y-1">
        {payload.map((p) => (
          <div key={p.dataKey} className="flex items-center gap-3 text-[12px]">
            <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
            <span className="text-[var(--ds-ink-muted)]">{t(p.dataKey === "revenue" ? "chart.revenue" : "chart.orders")}</span>
            <span className="ms-auto font-semibold tabular-nums">
              {p.dataKey === "revenue" ? formatCurrency(p.value) : p.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** أداء المبيعات — السلسلة اليومية الحقيقية (صافي كل يوم تجاري من
 *  GET /analytics/overview)، وبدل «أفضل المنتجات» الوهمية: أعلى
 *  المصادر المنسوبة لآخر لمسة من /analytics/dashboard بوسم صريح. */
export default function SalesPerformance() {
  const t = useT();
  const live = useSalesStats();
  const data = live?.trend || [];
  const netSales = live?.netSales ?? null;
  const orders = live?.orders ?? null;
  const { lang } = useI18n();
  const sources = bucketSources(live?.sources ?? []);
  const sourcesTotal = sources.reduce((sum, s) => sum + (Number(s.revenue) || 0), 0);
  const allZero = data.length > 0 && data.every((d) => !(Number(d.revenue) > 0));
  const chartPending = !live || (data.length === 0 && live.overviewLoading);
  const chartUnavailable = Boolean(live?.dashboardError || live?.overviewError || (data.length === 0 && !chartPending));
  const chartHeight = chartUnavailable ? "min-h-16 py-2" : "min-h-[200px] flex-1";

  return (
    <DashSection
      title={t("home.salesPerformance.title")}
      action={t("home.viewAnalytics")}
      actionTo="/analytics"
      className="h-full"
    >
      <div className="flex items-center justify-between gap-3 mb-3">
        <span className="text-[13px] font-medium text-[var(--ds-ink-muted)]">
          {t("chart.revenue")}
        </span>
        <div className="flex items-center gap-3 text-end">
          <div>
            <div className="text-[12px] text-[var(--ds-ink-muted)]">{t("chart.revenue")}</div>
            <div className="text-[18px] font-semibold tabular-nums leading-none">
              {netSales == null ? "—" : formatCurrency(netSales, true)}
            </div>
          </div>
          <div className="hidden sm:block">
            <div className="text-[12px] text-[var(--ds-ink-muted)]">{t("home.avgOrder")}</div>
            <div className="text-[18px] font-semibold tabular-nums leading-none">
              {netSales == null || !orders ? "—" : formatCurrency(Math.round(netSales / orders))}
            </div>
          </div>
        </div>
      </div>

      <div className={`${chartHeight} -mx-1 transition-[height] duration-200`}>
        {!live ? (
          <div className="h-full">
            <DashSkeleton className="h-[150px] w-full" />
          </div>
        ) : live.dashboardError || live.overviewError ? (
          <PageState
            kind="error"
            title={live.dashboardError || live.overviewError}
            action={{ label: t("common.retry", "Retry"), onClick: live.dashboardError ? live.retryDashboard : live.retryOverview }}
          />
        ) : data.length === 0 && live.overviewLoading ? (
          <div className="h-full">
            <DashSkeleton className="h-[150px] w-full" />
          </div>
        ) : data.length === 0 || allZero ? (
          <>
            <PageState kind="empty-first" title={t("analytics.noData", "No sales in the last 30 days yet.")} />
            <div className="-mt-6 flex flex-wrap justify-center gap-2 pb-2">
              <Link to="/cashier/products/new" className={`ds-btn ds-btn--secondary ds-btn--sm ${DASH_FOCUS}`}>{t("home.addProduct", "Add a product")}</Link>
              <Link to="/cashier/pos" className={`ds-btn ds-btn--ghost ds-btn--sm ${DASH_FOCUS}`}>{t("home.openPos", "Open the POS")}</Link>
            </div>
          </>
        ) : (
          <Suspense fallback={<DashSkeleton className="h-full w-full" />}>
            <SalesAreaChart data={data} gradientId="revGrad" primary isRtl={lang === "ar"} tooltip={<ChartTooltip t={t} />} />
          </Suspense>
        )}
      </div>

      {sources.length > 0 && (
        <div className="mt-4 border-t border-[var(--ds-line)] pt-4" data-testid="attributed-by-source">
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-[13px] font-medium text-[var(--ds-ink-muted)]">{t("analytics.topSources")}</span>
            <span className="text-[12px] text-[var(--ds-ink-muted)]">{t("analytics.attributedHint")}</span>
          </div>
          <ul className="space-y-4">
            {sources.map((s, i) => (
              <li key={s.source} className="flex items-center gap-3">
                <span className="w-4 text-[12px] font-semibold tabular-nums text-[var(--ds-ink-muted)]">{i + 1}</span>
                <span className="text-[13px] font-medium flex-1 leading-snug">{sourceLabel(s.source, lang === "ar")}</span>
                <span className="text-[12px] text-[var(--ds-ink-muted)] tabular-nums">{s.conversions}{sourcesTotal > 0 ? ` · ${Math.round((Number(s.revenue) / sourcesTotal) * 100)}${lang === "ar" ? "٪" : "%"}` : ""}</span>
                <span className="w-20 text-end text-[13px] font-semibold tabular-nums">{formatCurrency(Number(s.revenue), true)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </DashSection>
  );
}
