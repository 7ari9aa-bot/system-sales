import React, { Suspense, lazy } from "react";

// recharts lives in its own chunk (SalesAreaChart): it was ~85% of the
// Home route chunk and blocked the KPI paint on first load.
const SalesAreaChart = lazy(
  () => import("@/components/dashboard/sections/SalesAreaChart"),
);
import { DashSection, DashSkeleton, DASH_FOCUS } from "@/components/dashboard/DashCard";
import { PageState } from "@/components/ds";
import "@/components/ds/ds.css";
import { Link } from "react-router-dom";
import { bucketSources, formatCurrency, formatDayLabel, sourceLabel } from "@/lib/dashboardData";
import useSalesStats from "@/hooks/useSalesStats";
import { useI18n } from "@/lib/i18n";

function ChartTooltip({ active = false, payload = null, isRtl = false }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-[var(--ds-line)] bg-[var(--ds-surface-raised)] px-3 py-2.5 text-[var(--ds-ink)] shadow-[var(--ds-shadow-float)]">
      <div className="mb-1 text-[12px] text-[var(--ds-ink-muted)]">{formatDayLabel(payload[0]?.payload?.label)}</div>
      <div className="space-y-1">
        {payload.map((p) => (
          <div key={p.dataKey} className="flex items-center gap-3 text-[12px]">
            <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
            <span className="text-[var(--ds-ink-muted)]">{isRtl ? "صافي المبيعات" : "Net sales"}</span>
            <span className="ms-auto font-semibold tabular-nums">{formatCurrency(p.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function ApparelSalesPerformance() {
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const live = useSalesStats();
  const data = live?.trend || [];
  const orders = live?.orders ?? null;
  const sources = bucketSources(live?.sources ?? []);
  const sourcesTotal = sources.reduce((sum, s) => sum + (Number(s.revenue) || 0), 0);
  const allZero = data.length > 0 && data.every((d) => Number(d.revenue) === 0);
  const chartPending = !live || (data.length === 0 && live.overviewLoading);
  const chartUnavailable = Boolean(
    live?.dashboardError || live?.overviewError || (data.length === 0 && !chartPending)
  );
  const chartHeight = chartUnavailable ? "min-h-16 py-2" : "min-h-[200px] flex-1";

  return (
    <DashSection
      title={isRtl ? "أداء المبيعات (آخر 30 يومًا)" : "Sales performance (last 30 days)"}
      action={isRtl ? "التحليلات المفصلة" : "Detailed Analytics"}
      actionTo="/analytics"
      className="h-full"
    >
      <div className="flex items-center justify-between gap-3 mb-3">
        <span className="text-[13px] font-medium text-[var(--ds-ink-muted)]">
          {isRtl ? "صافي المبيعات اليومي" : "Daily net sales"}
        </span>
        <div className="flex items-center gap-3 text-end">
          <div>
            <div className="text-[12px] text-[var(--ds-ink-muted)]">
              {isRtl ? "متوسط قيمة الطلب (30 يومًا)" : "Avg order (30 days)"}
            </div>
            <div className="font-display text-[18px] font-semibold tabular-nums leading-none">
              {live?.overviewLoading
                ? <DashSkeleton className="h-[18px] w-20" />
                : live?.netAov == null || !orders
                  ? "—"
                  : formatCurrency(live.netAov)}
            </div>
          </div>
        </div>
      </div>

      <div className={`${chartHeight} -mx-1 transition-[height] duration-200`}>
        {chartPending ? (
          <div className="h-full">
            <DashSkeleton className="h-[150px] w-full" />
          </div>
        ) : live.dashboardError || live.overviewError ? (
          <PageState
            kind="error"
            title={live.dashboardError || live.overviewError}
            action={{
              label: isRtl ? "إعادة المحاولة" : "Retry",
              onClick: live.dashboardError ? live.retryDashboard : live.retryOverview,
            }}
          />
        ) : data.length === 0 || allZero ? (
          <>
          <PageState
            kind="empty-first"
            title={isRtl ? "لا توجد مبيعات في آخر 30 يومًا بعد." : "No sales in the last 30 days yet."}
          />
          <div className="-mt-6 flex flex-wrap justify-center gap-2 pb-2">
            <Link to="/cashier/products/new" className={`ds-btn ds-btn--secondary ds-btn--sm ${DASH_FOCUS}`}>{isRtl ? "أضف منتجًا" : "Add a product"}</Link>
            <Link to="/cashier/pos" className={`ds-btn ds-btn--ghost ds-btn--sm ${DASH_FOCUS}`}>{isRtl ? "افتح نقطة البيع" : "Open the POS"}</Link>
          </div>
          </>
        ) : (
          <Suspense fallback={<DashSkeleton className="h-full w-full" />}>
            <SalesAreaChart
              data={data}
              gradientId="apparelRevenueGrad"
              tooltip={<ChartTooltip isRtl={isRtl} />}
              isRtl={isRtl}
            />
          </Suspense>
        )}
      </div>

      {sources.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--ds-line)] pt-3 text-[12px] text-[var(--ds-ink-muted)]">
          <span className="font-medium text-[var(--ds-ink)]">
            {isRtl ? "المبيعات المنسوبة إلى مصادرها (آخر 30 يومًا):" : "Attributed sales by source (last 30 days):"}
          </span>
          <div className="flex items-center gap-3 flex-wrap">
            {sources.map((s, i) => (
              <span key={s.channel || s.source} className="inline-flex items-center gap-3">
                <span className="w-1.5 h-1.5 rounded-full" style={{ background: `hsl(var(--chart-${(i % 5) + 1}))` }} />
                <span>{sourceLabel(s.channel || s.source, isRtl)}</span>
                <span className="font-semibold text-[var(--ds-ink)]">{formatCurrency(s.revenue)}{sourcesTotal > 0 ? <span className="font-normal text-[var(--ds-ink-muted)]"> · {Math.round((Number(s.revenue) / sourcesTotal) * 100)}{isRtl ? "٪" : "%"}</span> : null}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </DashSection>
  );
}
