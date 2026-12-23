import React from "react";
import { DollarSign, ShoppingBag, Sparkles, TrendingUp, Users } from "lucide-react";
import { DashKpi, DashKpiSkeleton } from "@/components/dashboard/DashCard";
import { Notice } from "@/components/ds";
import "@/components/ds/ds.css";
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
        {usage?.error && (
          <div className="col-span-full">
            <Notice tone="warning" action={{ label: t("common.retry", "Retry"), onClick: usage.retry }}>{usage.error}</Notice>
          </div>
        )}
        {[0, 1, 2, 3, 4].map((i) => <DashKpiSkeleton key={i} className={i === 4 ? "col-span-2 xl:col-span-1" : undefined} />)}
      </div>
    );
  }

  return (
    <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5" data-testid="dash-pulse">
      {live.dashboardError && (
        <div className="col-span-full">
          <Notice tone="danger" action={{ label: t("common.retry", "Retry"), onClick: live.retryDashboard }}>{live.dashboardError}</Notice>
        </div>
      )}
      {usage?.error && (
        <div className="col-span-full">
          <Notice tone="warning" action={{ label: t("common.retry", "Retry"), onClick: usage.retry }}>{usage.error}</Notice>
        </div>
      )}
      <DashKpi
        label={t("home.netSales")}
        value={netSales == null ? "—" : formatCurrency(netSales)}
        sub={orders == null ? undefined : t("home.xOrders", { n: orders })}
        delta={live.netSalesDelta}
        to="/cashier/pos"
        icon={DollarSign}
      />
      <DashKpi
        label={t("home.orders")}
        value={orders == null ? "—" : formatCount(orders)}
        delta={live.ordersDelta}
        to="/cashier/pos"
        icon={ShoppingBag}
      />
      <DashKpi
        label={t("home.customers")}
        value={customers == null ? "—" : formatCount(customers)}
        to="/customers"
        icon={Users}
      />
      <DashKpi
        label={t("home.aiOrders")}
        value={aiOrders == null ? "—" : formatCount(aiOrders)}
        sub={aiOrders == null ? undefined : t("home.aiOrdersHint")}
        to="/sales-assistant"
        icon={Sparkles}
      />
      <DashKpi className="col-span-2 xl:col-span-1"
        label={t("home.aiSpend")}
        value={aiCost == null ? "—" : formatCurrency(Number(aiCost), false, "USD")}
        sub={t("home.thisMonth")}
        to="/usage"
        icon={TrendingUp}
      />
      {live.asOf && (
        <p className="col-span-full text-[12px] tabular-nums text-[var(--ds-ink-muted)]">
          {freshnessLabel(live.asOf, t, lang, live.timezone)}
        </p>
      )}
    </div>
  );
}
