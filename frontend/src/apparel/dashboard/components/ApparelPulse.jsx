import React from "react";
import { Banknote, ReceiptText, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { KpiCard, KpiSkeleton, Skeleton } from "@/components/dashboard/ui";
import { formatCount, formatCurrency } from "@/lib/dashboardData";
import { useI18n, useT } from "@/lib/i18n";
import { freshnessLabel } from "@/components/analytics/MetricCard";
import useSalesStats from "@/hooks/useSalesStats";
import useUsageSummary from "@/hooks/useUsageSummary";

export default function ApparelPulse() {
  const { lang } = useI18n();
  const t = useT();
  const isRtl = lang !== "en";
  const live = useSalesStats();
  const usage = useUsageSummary();

  const netSales = live?.netSales ?? null;
  const grossSales = live?.grossRevenue ?? null;
  const refunded = live?.refundedAmount ?? null;
  const orders = live?.orders ?? null;
  const customers = live?.customers ?? null;
  const aiOrders = live?.aiOrders ?? null;
  const aiCost = usage?.totals?.cost ?? null;
  // A KPI whose read FAILED (or whose field the server omitted) is not
  // "still loading": painting a skeleton forever reads as an empty/broken
  // card. Skeleton only while the read is genuinely in flight; a failed
  // or absent figure is an honest dash next to the retry banner.
  const overviewPending = Boolean(live?.overviewLoading);
  const kpiValue = (value, pending, width, format) =>
    value != null ? format(value) : pending ? <Skeleton className={`h-6 ${width}`} /> : "—";

  if (!live) {
    return (
      <div className="flex flex-col gap-3" data-testid="apparel-pulse">
        {usage?.error && (
          <div role="status" className="col-span-full flex items-center justify-between gap-3 text-[11.5px] text-muted-foreground">
            <span>{usage.error}</span>
            <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">
              {isRtl ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        )}
        <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <KpiSkeleton key={i} className={i === 2 ? "col-span-2 md:col-span-1" : undefined} />
          ))}
        </div>
        <Skeleton className="h-10 w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3" data-testid="apparel-pulse">
      {live.dashboardError && (
        <div role="alert" className="col-span-full flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <span>{live.dashboardError}</span>
          <button type="button" onClick={live.retryDashboard} className="shrink-0 underline">
            {isRtl ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      )}
      {usage?.error && (
        <div role="status" className="col-span-full flex items-center justify-between gap-3 text-[11.5px] text-muted-foreground">
          <span>{usage.error}</span>
          <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">
            {isRtl ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      )}

      <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3">
      {/* Net Apparel Sales */}
      <KpiCard
        label={isRtl ? "صافي المبيعات (آخر 30 يومًا)" : "Net sales (last 30 days)"}
        value={kpiValue(netSales, overviewPending, "w-28", formatCurrency)}
        sub={
          refunded > 0 && grossSales != null
            ? (
                // Each amount+currency stays on one line: the plain string
                // wrapped leaving «ج.م» alone on a second line (live).
                <>
                  <span className="whitespace-nowrap">{isRtl ? `قبل المرتجعات ${formatCurrency(grossSales)}` : `Gross ${formatCurrency(grossSales)}`}</span>
                  {" · "}
                  <span className="whitespace-nowrap">{isRtl ? `مرتجعات ${formatCurrency(refunded)}` : `refunded ${formatCurrency(refunded)}`}</span>
                </>
              )
            : orders == null ? undefined : (isRtl ? `${orders} طلب في آخر 30 يومًا` : `${orders} orders in the last 30 days`)
        }
        delta={live.netSalesDelta}
        to="/cashier/sales"
        accent={{ icon: <Banknote />, bg: "bg-primary/10", color: "text-primary" }}
      />

      {/* Garments & Variant Orders */}
      <KpiCard
        label={isRtl ? "الطلبات (آخر 30 يومًا)" : "Orders (last 30 days)"}
        value={kpiValue(orders, overviewPending, "w-16", formatCount)}
        sub={isRtl ? "كل قنوات البيع" : "All sales channels"}
        delta={live.ordersDelta}
        to="/cashier/sales"
        accent={{ icon: <ReceiptText />, bg: "bg-primary/10", color: "text-primary" }}
      />

      {/* Fashion Store Customers */}
      <KpiCard
        label={isRtl ? "كل العملاء" : "All customers"}
        value={kpiValue(customers, false, "w-16", formatCount)}
        sub={isRtl ? "إجمالي العملاء المسجلين" : "Total registered customers"}
        to="/customers"
        accent={{ icon: <Users />, bg: "bg-muted", color: "text-muted-foreground" }}
      />

      </div>

      {/* الذكاء معلومة جانبية لا كارتان بحجم صافي المبيعات (P1 2026-12-16):
          شريط صغير واحد برقميه وروابطه. */}
      <div
        data-testid="apparel-ai-strip"
        className="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-2xl border border-border bg-card px-4 py-2.5 text-[12.5px]"
      >
        <Link to="/sales-assistant" className="inline-flex items-baseline gap-2 hover:underline">
          <span className="text-muted-foreground">{isRtl ? "طلبات قناة الذكاء (آخر 30 يومًا)" : "AI-channel orders (last 30 days)"}</span>
          <b className="tabular-nums">{kpiValue(aiOrders, false, "w-10", formatCount)}</b>
        </Link>
        {live?.asOf && (
          <span className="tabular-nums text-muted-foreground">
            {freshnessLabel(live.asOf, t, lang, live.timezone)}
          </span>
        )}
        <Link to="/usage" className="inline-flex items-baseline gap-2 hover:underline">
          <span className="text-muted-foreground">{isRtl ? "تكلفة الذكاء (هذا الشهر)" : "AI cost (this month)"}</span>
          <b className="tabular-nums">{kpiValue(aiCost, usage == null, "w-16", (v) => formatCurrency(Number(v), false, "USD"))}</b>
        </Link>
      </div>
    </div>
  );
}
