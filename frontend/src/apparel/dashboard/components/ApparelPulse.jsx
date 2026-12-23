import React from "react";
import { Banknote, ReceiptText, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { DashKpi, DashKpiSkeleton, DashSkeleton, DASH_FOCUS } from "@/components/dashboard/DashCard";
import { Card, Notice } from "@/components/ds";
import "@/components/ds/ds.css";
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
    value != null ? format(value) : pending ? <DashSkeleton className={`h-6 ${width}`} /> : "—";

  if (!live) {
    return (
      <div className="flex flex-col gap-3" data-testid="apparel-pulse">
        {usage?.error && (
          <Notice tone="warning" action={{ label: isRtl ? "إعادة المحاولة" : "Retry", onClick: usage.retry }}>
            {usage.error}
          </Notice>
        )}
        <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <DashKpiSkeleton key={i} className={i === 2 ? "col-span-2 md:col-span-1" : undefined} />
          ))}
        </div>
        <DashSkeleton className="h-10 w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3" data-testid="apparel-pulse">
      {live.dashboardError && (
        <Notice tone="danger" action={{ label: isRtl ? "إعادة المحاولة" : "Retry", onClick: live.retryDashboard }}>
          {live.dashboardError}
        </Notice>
      )}
      {usage?.error && (
        <Notice tone="warning" action={{ label: isRtl ? "إعادة المحاولة" : "Retry", onClick: usage.retry }}>
          {usage.error}
        </Notice>
      )}

      <div className="grid auto-rows-fr grid-cols-2 gap-4 md:grid-cols-3">
      {/* Net Apparel Sales */}
      <DashKpi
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
        icon={Banknote}
      />

      {/* Garments & Variant Orders */}
      <DashKpi
        label={isRtl ? "الطلبات (آخر 30 يومًا)" : "Orders (last 30 days)"}
        value={kpiValue(orders, overviewPending, "w-16", formatCount)}
        sub={isRtl ? "كل قنوات البيع" : "All sales channels"}
        delta={live.ordersDelta}
        to="/cashier/sales"
        icon={ReceiptText}
      />

      {/* Fashion Store Customers */}
      <DashKpi
        label={isRtl ? "كل العملاء" : "All customers"}
        value={kpiValue(customers, false, "w-16", formatCount)}
        sub={isRtl ? "إجمالي العملاء المسجلين" : "Total registered customers"}
        to="/customers"
        icon={Users}
      />

      </div>

      {/* الذكاء معلومة جانبية لا كارتان بحجم صافي المبيعات (P1 2026-12-16):
          شريط صغير واحد برقميه وروابطه. */}
      <Card
        data-testid="apparel-ai-strip"
        className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 py-2.5 text-[13px]"
      >
        <Link to="/sales-assistant" className={`inline-flex items-baseline gap-2 rounded-md hover:underline ${DASH_FOCUS}`}>
          <span className="text-[var(--ds-ink-muted)]">{isRtl ? "طلبات قناة الذكاء (آخر 30 يومًا)" : "AI-channel orders (last 30 days)"}</span>
          <b className="tabular-nums">{kpiValue(aiOrders, false, "w-10", formatCount)}</b>
        </Link>
        {live?.asOf && (
          <span className="tabular-nums text-[var(--ds-ink-muted)]">
            {freshnessLabel(live.asOf, t, lang, live.timezone)}
          </span>
        )}
        <Link to="/usage" className={`inline-flex items-baseline gap-2 rounded-md hover:underline ${DASH_FOCUS}`}>
          <span className="text-[var(--ds-ink-muted)]">{isRtl ? "تكلفة الذكاء (هذا الشهر)" : "AI cost (this month)"}</span>
          <b className="tabular-nums">{kpiValue(aiCost, usage == null, "w-16", (v) => formatCurrency(Number(v), false, "USD"))}</b>
        </Link>
      </Card>
    </div>
  );
}
