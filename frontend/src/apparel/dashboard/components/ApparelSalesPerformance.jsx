import React from "react";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";
import { SectionCard, Skeleton } from "@/components/dashboard/ui";
import { formatCurrency } from "@/lib/dashboardData";
import useSalesStats from "@/hooks/useSalesStats";
import { useI18n } from "@/lib/i18n";

function ChartTooltip({ active = false, payload = null, isRtl = false }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-border bg-popover shadow-lg px-3 py-2.5">
      <div className="text-[11px] text-muted-foreground mb-1">{payload[0]?.payload?.label}</div>
      <div className="space-y-1">
        {payload.map((p) => (
          <div key={p.dataKey} className="flex items-center gap-2 text-[12px]">
            <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
            <span className="text-muted-foreground">
              {p.dataKey === "revenue"
                ? (isRtl ? "مبيعات الملابس" : "Apparel Revenue")
                : (isRtl ? "عدد الطلبات" : "Orders")}
            </span>
            <span className="font-semibold tabular-nums ml-auto">
              {p.dataKey === "revenue" ? formatCurrency(p.value) : p.value}
            </span>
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
  const sources = (live?.sources ?? []).slice(0, 4);
  const chartPending = !live || (data.length === 0 && live.overviewLoading);
  const chartUnavailable = Boolean(
    live?.dashboardError || live?.overviewError || (data.length === 0 && !chartPending)
  );
  const chartHeight = chartUnavailable ? "min-h-16 py-2" : "h-[200px]";

  return (
    <SectionCard
      title={isRtl ? "أداء مبيعات الملابس والمواسم" : "Apparel Sales & Seasonal Trend"}
      action={isRtl ? "التحليلات المفصلة" : "Detailed Analytics"}
      actionTo="/analytics"
      className="h-full"
      bodyClassName="pt-2"
    >
      <div className="flex items-center justify-between gap-3 mb-3">
        <span className="text-[12.5px] font-medium text-muted-foreground">
          {isRtl ? "صافي إيرادات الملابس" : "Net Apparel Revenue"}
        </span>
        <div className="flex items-center gap-4 text-right">
          <div>
            <div className="text-[11px] text-muted-foreground">
              {isRtl ? "إجمالي الإيرادات" : "Total Revenue"}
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
              {netSales == null || orders == null
                ? "—"
                : formatCurrency(orders ? Math.round(netSales / orders) : 0)}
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
            className="grid min-h-12 place-items-center gap-2 px-4 text-center text-[12px] text-muted-foreground"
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
        ) : data.length === 0 ? (
          <div className="grid h-[150px] place-items-center text-center text-xs text-muted-foreground">
            <span>
              {isRtl
                ? "لا توجد حركات بيع مسجلة لهذا النطاق الزمني."
                : "No sales registered for this period."}
            </span>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="apparelRevenueGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#2563eb" stopOpacity={0.25} />
                  <stop offset="95%" stopColor="#2563eb" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" vertical={false} opacity={0.15} />
              <XAxis
                dataKey="label"
                axisLine={false}
                tickLine={false}
                tick={{ fontSize: 11, fill: "currentColor", opacity: 0.5 }}
              />
              <YAxis
                hide
                domain={["auto", "auto"]}
              />
              <Tooltip content={<ChartTooltip isRtl={isRtl} />} />
              <Area
                type="monotone"
                dataKey="revenue"
                stroke="#2563eb"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#apparelRevenueGrad)"
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>

      {sources.length > 0 && (
        <div className="mt-3 pt-2.5 border-t border-border/40 flex items-center justify-between gap-2 text-[11px] text-muted-foreground flex-wrap">
          <span className="font-medium text-foreground">
            {isRtl ? "قنوات بيع الملابس:" : "Apparel Sales Channels:"}
          </span>
          <div className="flex items-center gap-3 flex-wrap">
            {sources.map((s) => (
              <span key={s.channel || s.source} className="inline-flex items-center gap-1.5">
                <span className="w-1.5 h-1.5 rounded-full bg-blue-500" />
                <span>{s.channel || s.source}</span>
                <span className="font-semibold text-foreground">{formatCurrency(s.revenue)}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </SectionCard>
  );
}
