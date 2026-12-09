import React from "react";
import { DollarSign, Shirt, Sparkles, TrendingUp, Users } from "lucide-react";
import { KpiCard, KpiSkeleton } from "@/components/dashboard/ui";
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

  if (!live) {
    return (
      <div className="grid grid-cols-2 gap-px bg-border xl:grid-cols-5" data-testid="apparel-pulse">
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
    <div className="grid grid-cols-2 gap-px bg-border xl:grid-cols-5" data-testid="apparel-pulse">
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
        label={isRtl ? "صافي مبيعات الملابس" : "Apparel Net Sales"}
        value={netSales == null ? "—" : formatCurrency(netSales)}
        sub={
          refunded > 0 && grossSales != null
            ? (isRtl
                ? `قبل المرتجعات ${formatCurrency(grossSales)} · مرتجعات ${formatCurrency(refunded)}`
                : `Gross ${formatCurrency(grossSales)} · refunded ${formatCurrency(refunded)}`)
            : orders == null ? undefined : (isRtl ? `${orders} فاتورة بيع مسجلة` : `${orders} recorded sale invoices`)
        }
        delta={live.netSalesDelta}
        to="/cashier/pos"
        accent={{ icon: <DollarSign />, bg: "bg-blue-500/10", color: "text-blue-600 dark:text-blue-400" }}
      />

      {/* Garments & Variant Orders */}
      <KpiCard
        label={isRtl ? "فواتير البيع المسجلة" : "Recorded Sale Invoices"}
        value={orders == null ? "—" : formatCount(orders)}
        sub={isRtl ? "عدد الفواتير قبل خصم المرتجعات — كاشير وأونلاين" : "Invoice count before returns — POS & online"}
        delta={live.ordersDelta}
        to="/cashier/sales"
        accent={{ icon: <Shirt />, bg: "bg-violet-500/10", color: "text-violet-600 dark:text-violet-400" }}
      />

      {/* Fashion Store Customers */}
      <KpiCard
        label={isRtl ? "زبائن متجر الملابس" : "Fashion Clients"}
        value={customers == null ? "—" : formatCount(customers)}
        sub={isRtl ? "ملفات وقياسات الزبائن" : "Client Profiles & Sizes"}
        to="/customers"
        accent={{ icon: <Users />, bg: "bg-emerald-500/10", color: "text-emerald-600 dark:text-emerald-400" }}
      />

      {/* AI Fashion Assistant Sales */}
      <KpiCard
        label={isRtl ? "مبيعات مساعد الأزياء الذكي" : "AI Fashion Sales"}
        value={aiOrders == null ? "—" : formatCount(aiOrders)}
        sub={isRtl ? "استفسارات مقاسات وتنسيق" : "Size & Fitting Queries"}
        to="/sales-assistant"
        accent={{ icon: <Sparkles />, bg: "bg-amber-500/10", color: "text-amber-600 dark:text-amber-400" }}
      />

      {/* AI Compute Spend */}
      <KpiCard className="col-span-2 xl:col-span-1"
        label={isRtl ? "استهلاك الذكاء الاصطناعي" : "AI Usage"}
        value={aiCost == null ? "—" : formatCurrency(Number(aiCost), false, "USD")}
        sub={isRtl ? "خلال هذا الشهر" : "This Month"}
        to="/usage"
        accent={{ icon: <TrendingUp />, bg: "bg-indigo-500/10", color: "text-indigo-600 dark:text-indigo-400" }}
      />
    </div>
  );
}
