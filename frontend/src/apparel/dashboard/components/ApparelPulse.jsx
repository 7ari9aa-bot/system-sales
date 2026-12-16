import React from "react";
import { Banknote, Coins, ReceiptText, Sparkles, Users } from "lucide-react";
import { KpiCard, KpiSkeleton, Skeleton } from "@/components/dashboard/ui";
import { formatCount, formatCurrency } from "@/lib/dashboardData";
import { useI18n } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";
import useUsageSummary from "@/hooks/useUsageSummary";

export default function ApparelPulse() {
  const { lang } = useI18n();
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
      <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5" data-testid="apparel-pulse">
        {usage?.error && (
          <div role="status" className="col-span-full flex items-center justify-between gap-3 text-[11.5px] text-muted-foreground">
            <span>{usage.error}</span>
            <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">
              {isRtl ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        )}
        {[0, 1, 2, 3, 4].map((i) => (
          <KpiSkeleton key={i} className={i === 4 ? "col-span-2 xl:col-span-1" : undefined} />
        ))}
      </div>
    );
  }

  return (
    <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5" data-testid="apparel-pulse">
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

      {/* AI Fashion Assistant Sales */}
      <KpiCard
        label={isRtl ? "طلبات قناة الذكاء" : "AI-channel orders"}
        value={kpiValue(aiOrders, false, "w-16", formatCount)}
        sub={aiOrders != null && orders > 0 ? (isRtl ? `${Math.round((aiOrders / orders) * 100)}٪ من طلبات آخر 30 يومًا` : `${Math.round((aiOrders / orders) * 100)}% of last-30-day orders`) : (isRtl ? "في آخر 30 يومًا" : "In the last 30 days")}
        to="/sales-assistant"
        accent={{ icon: <Sparkles />, bg: "bg-chart-3/15", color: "text-chart-3" }}
      />

      {/* AI Compute Spend */}
      <KpiCard className="col-span-2 xl:col-span-1"
        label={isRtl ? "تكلفة الذكاء (هذا الشهر)" : "AI cost (this month)"}
        value={kpiValue(aiCost, usage == null, "w-24", (v) => formatCurrency(Number(v), false, "USD"))}
        sub={isRtl ? "بالدولار، منذ بداية الشهر" : "USD, month to date"}
        to="/usage"
        accent={{ icon: <Coins />, bg: "bg-chart-3/15", color: "text-chart-3" }}
      />
    </div>
  );
}
