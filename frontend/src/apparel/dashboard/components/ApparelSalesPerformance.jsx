import React, { Suspense, lazy } from "react";

// recharts lives in its own chunk (SalesAreaChart): it was ~85% of the
// Home route chunk and blocked the KPI paint on first load.
const SalesAreaChart = lazy(
  () => import("@/components/dashboard/sections/SalesAreaChart"),
);
import { SectionCard, Skeleton } from "@/components/dashboard/ui";
import { Link } from "react-router-dom";
import { bucketSources, formatCurrency, sourceLabel } from "@/lib/dashboardData";
import useSalesStats from "@/hooks/useSalesStats";
import { useI18n } from "@/lib/i18n";

function ChartTooltip({ active = false, payload = null, isRtl = false }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-border bg-popover shadow-lg px-3 py-2.5">
      <div className="text-[11px] text-muted-foreground mb-1">{payload[0]?.payload?.label}</div>
      <div className="space-y-1">
        {payload.map((p) => (
          <div key={p.dataKey} className="flex items-center gap-[3px] text-[12px]">
            <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
            <span className="text-muted-foreground">{isRtl ? "صافي المبيعات" : "Net sales"}</span>
            <span className="font-semibold tabular-nums ml-auto">{formatCurrency(p.value)}</span>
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
  const netSales = live?.netSales ?? null;
  const orders = live?.orders ?? null;
  const sources = bucketSources(live?.sources ?? []);
  const allZero = data.length > 0 && data.every((d) => !(Number(d.revenue) > 0));
  const chartPending = !live || (data.length === 0 && live.overviewLoading);
  const chartUnavailable = Boolean(
    live?.dashboardError || live?.overviewError || (data.length === 0 && !chartPending)
  );
  const chartHeight = chartUnavailable ? "min-h-16 py-2" : "min-h-[200px] flex-1";

  return (
    <SectionCard
      title={isRtl ? "أداء المبيعات (آخر 30 يوم)" : "Sales performance (last 30 days)"}
      action={isRtl ? "التحليلات المفصلة" : "Detailed Analytics"}
      actionTo="/analytics"
      className="h-full"
      bodyClassName="pt-2"
    >
      <div className="flex items-center justify-between gap-[3px] mb-3">
        <span className="text-[12.5px] font-medium text-muted-foreground">
          {isRtl ? "صافي المبيعات اليومي" : "Daily net sales"}
        </span>
        <div className="flex items-center gap-[3px] text-right">
          <div>
            <div className="text-[11px] text-muted-foreground">
              {isRtl ? "صافي المبيعات (30 يوم)" : "Net sales (30 days)"}
            </div>
            <div className="font-display text-[18px] font-semibold tabular-nums leading-none">
              {netSales == null ? "—" : formatCurrency(netSales, true)}
            </div>
          </div>
          <div className="hidden sm:block">
            <div className="text-[11px] text-muted-foreground">
              {isRtl ? "متوسط قيمة الطلب" : "Avg Order"}
            </div>
            <div className="font-display text-[18px] font-semibold tabular-nums leading-none">
              {netSales == null || !orders
                ? "—"
                : formatCurrency(Math.round(netSales / orders))}
            </div>
          </div>
        </div>
      </div>

      <div className={`${chartHeight} -mx-1 transition-[height] duration-200`}>
        {!live ? (
          <div className="h-full">
            <Skeleton className="h-[150px] w-full" />
          </div>
        ) : live.dashboardError || live.overviewError ? (
          <div
            role="alert"
            className="grid min-h-12 place-items-center gap-[3px] px-4 text-center text-[12px] text-muted-foreground"
          >
            <span className="max-w-full break-words">
              {live.dashboardError || live.overviewError}
            </span>
            <button
              type="button"
              onClick={live.dashboardError ? live.retryDashboard : live.retryOverview}
              className="text-primary hover:underline"
            >
              {isRtl ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        ) : data.length === 0 || allZero ? (
          <div className="grid h-[150px] place-items-center text-center text-xs text-muted-foreground">
            <span className="grid gap-[3px]">
              <span>{isRtl ? "لسه مفيش مبيعات في آخر 30 يوم." : "No sales in the last 30 days yet."}</span>
              <span className="flex justify-center gap-[3px]">
                <Link to="/cashier/products/new" className="font-medium text-primary hover:underline">{isRtl ? "أضف منتج" : "Add a product"}</Link>
                <Link to="/cashier/pos" className="font-medium text-primary hover:underline">{isRtl ? "افتح الكاشير" : "Open the POS"}</Link>
              </span>
            </span>
          </div>
        ) : (
          <Suspense fallback={<Skeleton className="h-full w-full" />}>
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
        <div className="mt-3 pt-2.5 border-t border-border/40 flex items-center justify-between gap-[3px] text-[11px] text-muted-foreground flex-wrap">
          <span className="font-medium text-foreground">
            {isRtl ? "المبيعات المنسوبة لمصادرها (آخر 30 يوم):" : "Attributed sales by source (last 30 days):"}
          </span>
          <div className="flex items-center gap-[3px] flex-wrap">
            {sources.map((s, i) => (
              <span key={s.channel || s.source} className="inline-flex items-center gap-[3px]">
                <span className="w-1.5 h-1.5 rounded-full" style={{ background: ["#2563eb", "#059669", "#d97706", "#7c3aed"][i % 4] }} />
                <span>{sourceLabel(s.channel || s.source, isRtl)}</span>
                <span className="font-semibold text-foreground">{formatCurrency(s.revenue)}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </SectionCard>
  );
}
