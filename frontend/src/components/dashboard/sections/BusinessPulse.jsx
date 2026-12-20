import React from "react";
import { DollarSign, ShoppingBag, Sparkles, TrendingUp, Users } from "lucide-react";
import { KpiCard, KpiSkeleton } from "@/components/dashboard/ui";
import { formatCount, formatCurrency } from "@/lib/dashboardData";
import { useI18n, useT } from "@/lib/i18n";
import { freshnessLabel } from "@/components/analytics/MetricCard";
import useSalesStats from "@/hooks/useSalesStats";
import useUsageSummary from "@/hooks/useUsageSummary";

/** نبض الأعمال — أرقام حقيقية فقط: صافي المبيعات والطلبات من read model
 *  السيرفر (صافي بعد المرتجعات)، العملاء عدد حقيقي، طلبات الذكاء من
 *  /analytics/dashboard والمصروف من /ai/usage/summary. مفيش نسب تغيّر
 *  وهمية — الـbackend مش بينشر delta، فالشارة مش بتظهر. */
export default function BusinessPulse() {
  const t = useT();
  const { lang } = useI18n();
  const live = useSalesStats();
  const usage = useUsageSummary();

  const netSales = live?.netSales ?? null;
  const orders = live?.orders ?? null;
  const customers = live?.customers ?? null;
  const aiOrders = live?.aiOrders ?? null;
  const aiCost = usage?.totals?.cost ?? null;

  if (!live) {
    return (
      <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5" data-testid="dash-pulse">
        {usage?.error && <div role="status" className="col-span-full flex items-center justify-between gap-3 text-[11.5px] text-muted-foreground">
          <span>{usage.error}</span>
          <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">{t("common.retry", "Retry")}</button>
        </div>}
        {[0, 1, 2, 3, 4].map((i) => <KpiSkeleton key={i} className={i === 4 ? "col-span-2 xl:col-span-1" : undefined} />)}
      </div>
    );
  }

  return (
    <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5" data-testid="dash-pulse">
      {live.dashboardError && <div role="alert" className="col-span-full flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
        <span>{live.dashboardError}</span>
        <button type="button" onClick={live.retryDashboard} className="shrink-0 underline">{t("common.retry", "Retry")}</button>
      </div>}
      {usage?.error && <div role="status" className="col-span-full flex items-center justify-between gap-3 text-[11.5px] text-muted-foreground">
        <span>{usage.error}</span>
        <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">{t("common.retry", "Retry")}</button>
      </div>}
      <KpiCard
        label={t("home.netSales")}
        value={netSales == null ? "—" : formatCurrency(netSales)}
        sub={orders == null ? undefined : t("home.xOrders", { n: orders })}
        delta={live.netSalesDelta}
        to="/cashier/pos"
        accent={{ icon: <DollarSign />, bg: "bg-primary/10", color: "text-primary" }}
      />
      <KpiCard
        label={t("home.orders")}
        value={orders == null ? "—" : formatCount(orders)}
        delta={live.ordersDelta}
        to="/cashier/pos"
        accent={{ icon: <ShoppingBag />, bg: "bg-accent/10", color: "text-accent" }}
      />
      <KpiCard
        label={t("home.customers")}
        value={customers == null ? "—" : formatCount(customers)}
        to="/customers"
        accent={{ icon: <Users />, bg: "bg-muted", color: "text-muted-foreground" }}
      />
      <KpiCard
        label={t("home.aiOrders")}
        value={aiOrders == null ? "—" : formatCount(aiOrders)}
        sub={aiOrders == null ? undefined : t("home.aiOrdersHint")}
        to="/sales-assistant"
        accent={{ icon: <Sparkles />, bg: "bg-chart-3/15", color: "text-chart-3" }}
      />
      <KpiCard className="col-span-2 xl:col-span-1"
        label={t("home.aiSpend")}
        value={aiCost == null ? "—" : formatCurrency(Number(aiCost), false, "USD")}
        sub={t("home.thisMonth")}
        to="/usage"
        accent={{ icon: <TrendingUp />, bg: "bg-chart-3/15", color: "text-chart-3" }}
      />
      {live.asOf && (
        <p className="col-span-full text-[11.5px] tabular-nums text-muted-foreground">
          {freshnessLabel(live.asOf, t, lang, live.timezone)}
        </p>
      )}
    </div>
  );
}
