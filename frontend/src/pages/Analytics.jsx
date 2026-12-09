import React, { Suspense, lazy, useState } from "react";
import { Link, useParams } from "react-router-dom";

// Detail page is its own lazy chunk; the overview route dispatches to it
// so the initial bundle carries no extra route code (budget margin ~65B).
const AnalyticsDetail = lazy(() => import("./AnalyticsDetail"));
import { PageHeader } from "@/components/dashboard/ui";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import {
  ColumnChart, Delta, Heatmap, Module, RankedRows, Sparkline,
  channelLabel, fmtCount, fmtMoney, fmtPct, num, tierOf, weekdayLabel,
} from "@/components/analytics/dense";
import { PeriodBar, insightText, periodLabel, useAnalytics, usePeriodState } from "./analyticsShared";

/**
 * صفحة التحليلات — 4 طبقات (بحث 2026-12-09، بروتوتايب معتمد):
 * شريط فترة، جملة إجابة + رؤى، شريط مؤشرات واحد بخطوط فاصلة، رسم رئيسي
 * + قنوات، ثم أقسام كثيفة. مفيش كروت متساوية طويلة ولا فراغ سفلي؛ كل
 * رقم من خدمة المقاييس المحكومة وبنفس الأساس في كل سطح.
 */
export default function Analytics() {
  const { metricId } = useParams();
  if (metricId) {
    return (
      <Suspense fallback={<div className="h-[360px] animate-pulse rounded-xl border border-border bg-card" aria-busy="true" />}>
        <AnalyticsDetail />
      </Suspense>
    );
  }
  return <AnalyticsOverview />;
}

function AnalyticsOverview() {
  const t = useT();
  const { period, custom, setPeriod, params, setParams } = usePeriodState();
  const { status, data, retry, lang } = useAnalytics(period, custom);
  const [selectedDay, setSelectedDay] = useState(null);
  const chartMetric = params.get("chart") || "net_sales";

  if (status === "workspace-unavailable") return <WorkspaceUnavailableNotice onRetry={retry} />;

  const env = data?.env || {};
  const prev = data?.previous || {};
  const orders = num(env.orders_count?.value) ?? 0;
  const prevOrders = num(prev.orders_count?.value) ?? 0;
  const tier = tierOf(orders);
  const trend = env.net_sales_trend?.rows || [];
  const prevTrend = prev.net_sales_trend?.rows || [];
  const comparisonCode = data?.comparison?.code;
  const detailHref = (slug) => `/analytics/${slug}?period=${period}` +
    (period === "custom" && custom.since ? `&since=${custom.since}&until=${custom.until}` : "");

  const dayLabel = (dateStr) => {
    const d = new Date(`${dateStr}T12:00:00`);
    return Number.isNaN(d.getTime()) ? dateStr
      : d.toLocaleDateString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB",
          { weekday: "short", day: "numeric", month: "short" });
  };

  const net = num(env.net_sales?.value);
  const popPct = num(env.period_over_period?.value);
  const bestDay = trend.length
    ? trend.reduce((a, r) => (num(r.net) > num(a.net) ? r : a), trend[0]) : null;
  let answer = "";
  if (data) {
    if (tier === "empty") {
      answer = t("analytics.answer.empty", { period: periodLabel(period, t) });
    } else if (tier === "sparse") {
      answer = t("analytics.answer.sparse", { n: fmtCount(orders), value: fmtMoney(net) });
    } else if (popPct != null && prevOrders >= 10) {
      answer = t("analytics.answer.netChange", {
        value: fmtMoney(net), period: periodLabel(period, t),
        direction: t(`analytics.answer.${popPct >= 0 ? "up" : "down"}`),
        pct: Math.abs(Math.round(popPct * 10) / 10),
        comparison: comparisonCode === "same_weekday"
          ? t("analytics.delta.vsSameWeekday") : t("analytics.delta.vsPrevious"),
        n: fmtCount(orders),
      });
    } else {
      answer = t("analytics.answer.net", {
        value: fmtMoney(net), period: periodLabel(period, t), n: fmtCount(orders),
      });
    }
    if (tier === "full" && bestDay && num(bestDay.net) > 0) {
      answer += ` ${t("analytics.answer.bestDay", {
        day: dayLabel(bestDay.date), value: fmtMoney(bestDay.net) })}`;
    }
  }

  const margin = env.gross_margin || {};
  const coverage = num(margin.coverage);
  const profitSetup = coverage != null && coverage < 50;
  const returns = env.return_rate || {};

  const kpis = [
    { id: "net_sales", slug: "net-sales", label: t("analytics.kpi.net_sales"),
      value: fmtMoney(net), spark: trend.map((r) => r.net),
      delta: <Delta current={net} previous={prev.net_sales?.value} orders={orders}
        prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} /> },
    { id: "profit", slug: "profit", label: t("analytics.kpi.profit"),
      value: profitSetup ? "—" : fmtMoney(margin.gross_profit),
      sub: profitSetup
        ? t("analytics.kpi.profitSetup")
        : margin.value != null
          ? t("analytics.kpi.margin", { value: fmtPct(margin.value) })
          : coverage != null
            ? t("analytics.kpi.profitCoverage", { pct: Math.round(coverage) }) : null,
      delta: profitSetup ? null : <Delta current={margin.gross_profit}
        previous={prev.gross_margin?.gross_profit} orders={orders} prevOrders={prevOrders}
        comparisonCode={comparisonCode} t={t} /> },
    { id: "orders", slug: "orders-aov", label: t("analytics.kpi.orders"),
      value: fmtCount(orders), spark: trend.map((r) => r.orders),
      delta: <Delta current={orders} previous={prevOrders} unit="count" orders={orders}
        prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} /> },
    { id: "aov", slug: "orders-aov", label: t("analytics.kpi.aov"),
      value: fmtMoney(env.aov?.value),
      spark: trend.map((r) => (r.orders ? num(r.net) / r.orders : null)),
      delta: <Delta current={env.aov?.value} previous={prev.aov?.value} orders={orders}
        prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} /> },
    { id: "returns", slug: "returns", label: t("analytics.kpi.returns"),
      value: tier === "sparse" || tier === "empty" ? fmtMoney(returns.refunded) : fmtPct(returns.value),
      sub: t("analytics.kpi.returnsOf", {
        returned: fmtCount(returns.returned_units), sold: fmtCount(returns.n) }),
      spark: trend.map((r) => r.refunded),
      delta: <Delta current={returns.value} previous={prev.return_rate?.value} unit="pct"
        invert orders={orders} prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} /> },
  ];

  const chartSeries = {
    net_sales: { points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date, value: r.net, orders: r.orders })),
      prev: prevTrend.map((r) => r.net), format: fmtMoney },
    orders: { points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date, value: r.orders, orders: r.orders })),
      prev: prevTrend.map((r) => r.orders), format: fmtCount },
    aov: { points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date,
        value: r.orders ? num(r.net) / r.orders : 0, orders: r.orders })),
      prev: prevTrend.map((r) => (r.orders ? num(r.net) / r.orders : 0)), format: fmtMoney },
    returns: { points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date, value: r.refunded, orders: r.orders })),
      prev: prevTrend.map((r) => r.refunded), format: fmtMoney },
    profit: { points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date, value: r.net, orders: r.orders })),
      prev: prevTrend.map((r) => r.net), format: fmtMoney },
  };
  const chart = chartSeries[chartMetric] || chartSeries.net_sales;
  const chartTitle = kpis.find((k) => k.id === chartMetric)?.label || t("analytics.kpi.net_sales");

  const channelRows = (env.channel_sales?.rows || []).map((r) => ({
    label: channelLabel(r.channel, lang), barValue: r.net_item_revenue,
    valueText: fmtMoney(r.net_item_revenue),
    shareText: tier === "sparse" || tier === "growing"
      ? t("analytics.module.orders", { n: fmtCount(r.orders) })
      : r.share_pct != null ? fmtPct(r.share_pct) : null,
  }));
  const channelTotal = (env.channel_sales?.rows || [])
    .reduce((s, r) => s + (num(r.net_item_revenue) ?? 0), 0);

  const productRows = (rows, valueKey, format) => (rows || []).slice(0, 5).map((r) => ({
    label: r.title, barValue: r[valueKey], valueText: format(r[valueKey]),
    sub: `${t("analytics.module.pieces", { n: fmtCount(r.units) })}${r.category ? ` · ${r.category}` : ""}`,
  }));
  const sizeRows = [...(env.size_curve?.by_size || []), ...(env.size_curve?.by_colour || [])]
    .sort((a, b) => (b.units_sold || 0) - (a.units_sold || 0)).slice(0, 5)
    .map((r) => ({
      label: r.label, barValue: r.units_sold,
      valueText: t("analytics.module.soldOf", {
        sold: fmtCount(r.units_sold), total: fmtCount((r.units_sold || 0) + (r.on_hand || 0)) }),
      shareText: r.sell_through_pct != null ? fmtPct(r.sell_through_pct) : null,
    }));
  const dead = env.dead_stock || {};
  const ageingRows = (dead.ageing_bands || []).filter((b) => b.units > 0).map((b) => ({
    label: t(`analytics.module.ageing.${b.band}`, b.band), barValue: b.value_at_cost,
    valueText: fmtMoney(b.value_at_cost),
    shareText: t("analytics.module.pieces", { n: fmtCount(b.units) }),
  }));
  const sellRows = (() => {
    const byProduct = new Map();
    for (const r of env.sell_through?.rows || []) {
      const b = byProduct.get(r.product_title) || { sold: 0, onHand: 0 };
      b.sold += r.units_sold || 0;
      b.onHand += r.on_hand || 0;
      byProduct.set(r.product_title, b);
    }
    return [...byProduct.entries()]
      .map(([label, b]) => ({ label, ...b, total: b.sold + b.onHand }))
      .filter((b) => b.total > 0)
      .sort((a, b) => b.sold - a.sold).slice(0, 5)
      .map((b) => ({
        label: b.label, barValue: b.total ? (b.sold / b.total) * 100 : 0, barMax: 100,
        valueText: fmtPct(b.total ? (b.sold / b.total) * 100 : null),
        sub: t("analytics.module.soldOf", { sold: fmtCount(b.sold), total: fmtCount(b.total) }),
      }));
  })();
  const branchRows = (env.branch_performance?.rows || []).slice(0, 5).map((r) => ({
    label: r.branch_name || "—", barValue: r.sales, valueText: fmtMoney(r.sales),
    // Till gross, unlike the net headline — label the basis on the row so
    // 560 beside net 450 explains itself (returns are the difference).
    sub: `${t("analytics.module.receipts", { n: fmtCount(r.receipts) })} · ${t("analytics.basis.gross")}`,
  }));
  const teamRows = tier === "full" || tier === "growing"
    ? (env.cashier_performance?.rows || []).slice(0, 5).map((r) => ({
        label: r.cashier_name || "—", barValue: r.sales, valueText: fmtMoney(r.sales),
        sub: `${t("analytics.module.receipts", { n: fmtCount(r.receipts) })} · ${t("analytics.module.shifts", { n: fmtCount(r.shifts) })} · ${t("analytics.basis.gross")}`,
      }))
    : [];
  const busyRows = env.busy_hours?.rows || [];
  const busyReceipts = num(env.busy_hours?.n) ?? 0;
  const peak = busyRows.length
    ? busyRows.reduce((a, r) => (r.receipts > a.receipts ? r : a), busyRows[0]) : null;

  const section = (title, children) => (
    <section className="space-y-2">
      <h2 className="text-[14px] font-bold text-muted-foreground">{title}</h2>
      {children}
    </section>
  );

  return (
    <div className="animate-fade-in space-y-3 text-foreground">
      <PageHeader title={t("analytics.title")} subtitle={t("analytics.subtitle")} />
      <PeriodBar period={period} custom={custom} setPeriod={setPeriod} data={data}
        askHref={`/sales-assistant?q=${encodeURIComponent(t("analytics.card.net_sales.ask"))}`} />

      {status === "error" ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card p-4 text-[13px] text-muted-foreground">
          <span>{t("analytics.error")}</span>
          <button type="button" onClick={retry} className="font-semibold text-primary underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : !data ? (
        <div className="space-y-3" aria-busy="true">
          <div className="h-[52px] animate-pulse rounded-xl border border-border bg-card" />
          <div className="h-[88px] animate-pulse rounded-xl border border-border bg-card" />
          <div className="h-[260px] animate-pulse rounded-xl border border-border bg-card" />
          <span className="sr-only">{t("common.loading", "Loading…")}</span>
        </div>
      ) : (
        <div className={cn("space-y-3", status === "loading" && "opacity-60")}>
          <div className="rounded-xl border border-border bg-card p-3.5">
            <p className="text-[15px] font-bold leading-relaxed">{answer}</p>
            {data.insights?.filter((ins) => ins.code !== "dead_stock_locked").length ? (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {data.insights.filter((ins) => ins.code !== "dead_stock_locked").map((ins) => (
                  <Link key={ins.code} to={detailHref(ins.metric_id)}
                    className="rounded-full border border-border bg-surface px-2.5 py-1 text-[12px] font-semibold hover:border-primary hover:text-primary">
                    {insightText(ins, t, lang)}
                  </Link>
                ))}
              </div>
            ) : null}
            {tier === "empty" ? (
              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                <Link to="/cashier/pos" className="rounded-lg bg-primary px-3 py-2 text-[12.5px] font-semibold text-primary-foreground">
                  {t("analytics.empty.ctaSale")}
                </Link>
                <Link to="/cashier/inventory" className="rounded-lg border border-border px-3 py-2 text-[12.5px] font-semibold">
                  {t("analytics.empty.ctaProducts")}
                </Link>
                <span aria-hidden="true" className="ms-2 hidden items-end gap-1 opacity-40 sm:flex">
                  {[14, 22, 18, 30, 26].map((h, i) => (
                    <span key={i} className="w-3 rounded-t bg-muted-foreground/50" style={{ height: h }} />
                  ))}
                  <span className="ms-1 text-[11px] text-muted-foreground">{t("analytics.module.example")}</span>
                </span>
              </div>
            ) : null}
          </div>

          <div className="grid grid-cols-2 overflow-hidden rounded-xl border border-border bg-card md:grid-cols-5"
            role="group" aria-label={t("analytics.title")}>
            {kpis.map((k, i) => (
              <button key={k.id} type="button" aria-pressed={chartMetric === k.id}
                onClick={() => setParams((prev) => {
                  const p = new URLSearchParams(prev);
                  p.set("chart", k.id);
                  return p;
                }, { replace: true })}
                className={cn("min-w-0 border-border p-2 text-start transition-colors hover:bg-surface",
                  i > 0 && (i % 2 === 0 ? "border-s" : "md:border-s"),
                  i === kpis.length - 1 && "max-md:col-span-2",
                  chartMetric === k.id && "bg-surface")}
                style={chartMetric === k.id
                  ? { boxShadow: "inset 0 -2px 0 hsl(var(--primary))" } : undefined}>
                <span className="flex items-center justify-between gap-1">
                  <span className="truncate text-[12px] font-semibold text-muted-foreground">{k.label}</span>
                  <Link to={detailHref(k.slug)} onClick={(e) => e.stopPropagation()}
                    aria-label={`${k.label} — ${t("analytics.module.details")}`}
                    className="shrink-0 text-[11px] font-semibold text-primary hover:underline">
                    {t("analytics.module.details")}
                  </Link>
                </span>
                <span className="mt-0.5 block truncate text-[18px] font-bold leading-tight tabular-nums">
                  {k.value}
                </span>
                {k.sub ? <span className="block truncate text-[11.5px] text-muted-foreground">{k.sub}</span> : null}
                {tier !== "sparse" && tier !== "empty" && k.spark ? <Sparkline values={k.spark} /> : null}
                {k.delta ? <span className="mt-0.5 block">{k.delta}</span> : null}
              </button>
            ))}
          </div>

          {/* Main chart full width; channels packs with the sales cards
              below. Beside the chart a 1-row channels card stranded
              126px of empty column (live 2026-12-09) — a fixed row
              beside a tall chart always pays the chart's height. */}
          <Module title={`${chartTitle} — ${periodLabel(period, t)}`}
            detailHref={detailHref(kpis.find((k) => k.id === chartMetric)?.slug || "net-sales")}
            detailLabel={t("analytics.module.details")}>
            {tier === "empty" ? (
              <p role="status" className="py-8 text-center text-[12.5px] text-muted-foreground">
                {t("analytics.chart.empty")}
              </p>
            ) : (
              <>
                <ColumnChart points={chart.points} prevValues={tier === "sparse" ? [] : chart.prev}
                  annotations={data.annotations} lang={lang} height={tier === "full" || tier === "growing" ? 196 : 140} format={chart.format} t={t}
                  selected={selectedDay} onSelect={setSelectedDay}
                  partialLast={period !== "custom"} />
                {selectedDay != null && chart.points[selectedDay] ? (
                  <p className="mt-1 text-[12.5px] font-medium tabular-nums">
                    {t("analytics.chart.dayDetail", {
                      day: chart.points[selectedDay].label,
                      value: chart.format(chart.points[selectedDay].value),
                      n: fmtCount(chart.points[selectedDay].orders) })}
                  </p>
                ) : null}
              </>
            )}
          </Module>

          {/* Sales cards pack in masonry, tall first (channels, busy)
              so columns balance rich instead of stacking in one. */}
          {section(t("analytics.section.sales"), (
            <div className="gap-3 md:columns-2 lg:columns-3">
              {channelRows.length ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.channels")} detailHref={detailHref("channels")}
                detailLabel={t("analytics.module.details")}>
                {tier !== "sparse" && tier !== "empty" && channelTotal > 0 ? (
                  <div dir="ltr" className="mb-2 flex h-3 overflow-hidden rounded" aria-hidden="true">
                    {(env.channel_sales.rows || []).map((r, i) => (
                      <span key={r.channel} className="h-full"
                        style={{ width: `${Math.max(0, (num(r.net_item_revenue) / channelTotal) * 100)}%`,
                          backgroundColor: `color-mix(in srgb, hsl(var(--primary)) ${100 - i * 18}%, white)` }} />
                    ))}
                  </div>
                ) : null}
                <RankedRows rows={channelRows} emptyText={t("analytics.module.empty")} />
              </Module>
              ) : null}
              {peak || busyReceipts >= 30 ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.busyHours")} detailHref={detailHref("busy-hours")}
                detailLabel={t("analytics.module.details")}>
                {busyReceipts >= 30 ? <Heatmap rows={busyRows} lang={lang} t={t} />
                  : peak ? (
                    <p className="text-[13px]">
                      {t("analytics.insight.busy_peak", {
                        when: `${weekdayLabel(peak.weekday, lang)} ${peak.hour}:00`,
                        receipts: fmtCount(peak.receipts) })}
                    </p>
                  ) : null}
              </Module>
              ) : null}
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.branches")} detailHref={detailHref("net-sales")}
                detailLabel={t("analytics.module.details")}>
                <RankedRows rows={branchRows} emptyText={t("analytics.module.empty")} />
              </Module>
              {teamRows.length ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.team")} detailHref={detailHref("busy-hours")}
                detailLabel={t("analytics.module.details")}>
                <RankedRows rows={teamRows} emptyText={t("analytics.module.empty")} />
              </Module>
              ) : null}
            </div>
          ))}

          {/* Products + inventory pack as one masonry: in separate grid
              rows the row height is the tallest card, so a 1-row card
              strands 100px+ of empty column under it (live 2026-12-09,
              measured strandedBelow 102-136px while inside-card
              whitespace was 13px). Columns fill vertically instead. */}
          {section(t("analytics.section.productsInventory"), (
            <div className="gap-3 md:columns-2 xl:columns-3">
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.bestSellers")} detailHref={detailHref("products")}
                detailLabel={t("analytics.module.details")}>
                <RankedRows rows={productRows(env.best_sellers?.rows, "units", fmtCount)}
                  emptyText={t("analytics.module.empty")} />
              </Module>
              {env.most_profitable?.rows?.length ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.mostProfitable")} detailHref={detailHref("products")}
                detailLabel={t("analytics.module.details")}>
                <RankedRows rows={productRows(env.most_profitable?.rows, "gross_profit", fmtMoney)}
                  emptyText={t("analytics.module.empty")} />
              </Module>
              ) : null}
              {sizeRows.length ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.sizeColour")} detailHref={detailHref("size-colour")}
                detailLabel={t("analytics.module.details")}>
                <RankedRows rows={sizeRows} emptyText={t("analytics.module.empty")} />
              </Module>
              ) : null}
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.deadStock")} detailHref={detailHref("dead-stock")}
                detailLabel={t("analytics.module.details")}>
                <p className="mb-1">
                  <span className="block text-[15px] font-bold tabular-nums">
                    {t("analytics.module.locked", { value: fmtMoney(dead.value) })}
                  </span>
                  <span className="block text-[12px] text-muted-foreground">
                    {t("analytics.module.pieces", { n: fmtCount(dead.n) })} · {t("analytics.module.deadStockBasis")}
                    {ageingRows.length === 1 ? ` · ${ageingRows[0].label}` : ""}
                  </span>
                </p>
                {ageingRows.length === 1 ? null
                  : <RankedRows rows={ageingRows} emptyText={t("analytics.module.empty")} />}
              </Module>
              {sellRows.length ? (
              <Module className="mb-3 break-inside-avoid" title={t("analytics.module.sellThrough")} detailHref={detailHref("size-colour")}
                detailLabel={t("analytics.module.details")}>
                <p className="mb-1 text-[11.5px] text-muted-foreground">{t("analytics.module.sellThroughNote")}</p>
                <RankedRows rows={sellRows} emptyText={t("analytics.module.empty")} />
              </Module>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
