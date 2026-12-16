import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { ChevronRight, Download, ImageDown, MessageCircle } from "lucide-react";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import {
  ColumnChart, Delta, Heatmap, Module, RankedRows, SizeColourMatrix,
  buildCsv, channelLabel, downloadText, fmtCount, fmtMoney, fmtPct, num, tierOf,
} from "@/components/analytics/dense";
import {
  DETAIL_METRICS, PeriodBar, periodLabel, useAnalytics, usePeriodState,
} from "./analyticsShared";

/**
 * صفحة تفاصيل مقياس واحد — قالب واحد للـ9 مقاييس: سؤال، إجابة، رقم رئيسي
 * + مرتبط، رسم كبير بمقارنة متقطعة وتعليقات، تفكيكات، جدول مرتب بعدده،
 * «إزاي بيتحسب؟»، مرتبط، اسأل المساعد، تصدير. نفس أرقام النظرة العامة
 * من نفس الحمولة — مفيش حساب تاني في الواجهة.
 */
export default function AnalyticsDetail() {
  const t = useT();
  const { metricId } = useParams();
  const config = DETAIL_METRICS.find((m) => m.slug === metricId);
  const { period, custom, setPeriod } = usePeriodState();
  const { status, data, retry, lang, stale, dataPeriod } = useAnalytics(period, custom);
  const shownPeriod = stale && dataPeriod ? dataPeriod.period : period;
  const [breakdownId, setBreakdownId] = useState(null);
  const [selectedDay, setSelectedDay] = useState(null);
  // A day/breakdown picked under one metric+period is meaningless under
  // another; reset instead of showing stale detail under new data.
  useEffect(() => { setBreakdownId(null); setSelectedDay(null); },
    [metricId, period, custom.since, custom.until]);
  const chartRef = useRef(null);

  const env = data?.env || {};
  const prev = data?.previous || {};
  const orders = num(env.orders_count?.value) ?? 0;
  const prevOrders = num(prev.orders_count?.value) ?? 0;
  const tier = tierOf(orders);
  const trend = env.net_sales_trend?.rows || [];
  const prevTrend = prev.net_sales_trend?.rows || [];
  const comparisonCode = data?.comparison?.code;
  const periodSuffix = `?period=${period}` +
    (period === "custom" && custom.since ? `&since=${custom.since}&until=${custom.until}` : "");

  const dayLabel = (dateStr) => {
    const d = new Date(`${dateStr}T12:00:00`);
    return Number.isNaN(d.getTime()) ? dateStr
      : d.toLocaleDateString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB",
          { weekday: "short", day: "numeric", month: "short" });
  };
  const daily = (key, format) => ({
    points: trend.map((r) => ({ label: dayLabel(r.date), date: r.date, value: r[key], orders: r.orders })),
    prev: prevTrend.map((r) => r[key]), format,
  });
  const rowsOf = (rows, map) => (rows || []).map(map);

  const view = useMemo(() => {
    if (!config || !data) return null;
    const e = env[config.env] || {};
    const breakdowns = {
      channel: { id: "channel", rows: rowsOf(env.channel_sales?.rows, (r) => ({
        label: channelLabel(r.channel, lang), barValue: r.net_item_revenue,
        valueText: fmtMoney(r.net_item_revenue),
        shareText: r.share_pct != null && tier === "full" ? fmtPct(r.share_pct)
          : t("analytics.module.orders", { n: fmtCount(r.orders) }) })) },
      branch: { id: "branch", rows: rowsOf(env.branch_performance?.rows, (r) => ({
        label: r.branch_name || "—", barValue: r.sales, valueText: fmtMoney(r.sales),
        sub: `${t("analytics.module.receipts", { n: fmtCount(r.receipts) })} · ${t("analytics.basis.gross")}` })) },
      category: { id: "category", rows: rowsOf(env.gross_margin?.rows, (r) => ({
        label: r.label || "—", barValue: r.net_revenue, valueText: fmtMoney(r.net_revenue),
        shareText: r.margin_pct != null ? fmtPct(r.margin_pct) : null,
        sub: t("analytics.module.pieces", { n: fmtCount(r.units) }) })) },
      product: { id: "product", rows: rowsOf((env.best_sellers?.rows || []).filter((r) => (r.units || 0) > 0), (r) => ({
        label: r.title, barValue: r.units, valueText: fmtCount(r.units),
        sub: `${fmtMoney(r.net_revenue)}${r.category ? ` · ${r.category}` : ""}` })) },
      profitable: { id: "profitable", rows: rowsOf(env.most_profitable?.rows, (r) => ({
        label: r.title, barValue: r.gross_profit, valueText: fmtMoney(r.gross_profit),
        sub: t("analytics.module.pieces", { n: fmtCount(r.units) }) })) },
      reason: { id: "reason", rows: rowsOf(env.return_rate?.by_reason, (r) => ({
        label: r.reason, barValue: r.units, valueText: fmtMoney(r.refund),
        sub: t("analytics.module.pieces", { n: fmtCount(r.units) }) })) },
      returnedProduct: { id: "returnedProduct", rows: rowsOf(env.return_rate?.rows, (r) => ({
        label: r.product_title, barValue: r.returned_units, valueText: fmtMoney(r.refund),
        sub: `${r.variant_title || ""} · ${t("analytics.module.pieces", { n: fmtCount(r.returned_units) })}` })) },
      size: { id: "size", rows: rowsOf(env.size_curve?.by_size, (r) => ({
        label: r.label, barValue: r.units_sold,
        valueText: t("analytics.module.soldOf", { sold: fmtCount(r.units_sold),
          total: fmtCount((r.units_sold || 0) + (r.on_hand || 0)) }),
        shareText: r.sell_through_pct != null ? fmtPct(r.sell_through_pct) : null })) },
      colour: { id: "colour", rows: rowsOf(env.size_curve?.by_colour, (r) => ({
        label: r.label, barValue: r.units_sold,
        valueText: t("analytics.module.soldOf", { sold: fmtCount(r.units_sold),
          total: fmtCount((r.units_sold || 0) + (r.on_hand || 0)) }),
        shareText: r.sell_through_pct != null ? fmtPct(r.sell_through_pct) : null })) },
      matrix: { id: "matrix", matrix: true, rows: [] },
      team: { id: "team", rows: tier === "full" || tier === "growing"
        ? rowsOf(env.cashier_performance?.rows, (r) => ({
            label: r.cashier_name || "—", barValue: r.sales, valueText: fmtMoney(r.sales),
            sub: `${t("analytics.module.receipts", { n: fmtCount(r.receipts) })} · ${t("analytics.module.shifts", { n: fmtCount(r.shifts) })} · ${t("analytics.basis.gross")}` }))
        : [] },
      ageing: { id: "ageing", rows: rowsOf((env.dead_stock?.ageing_bands || []).filter((b) => b.units > 0), (b) => ({
        label: t(`analytics.module.ageing.${b.band}`, b.band), barValue: b.value_at_cost,
        valueText: fmtMoney(b.value_at_cost),
        shareText: t("analytics.module.pieces", { n: fmtCount(b.units) }) })) },
      deadProduct: { id: "deadProduct", rows: rowsOf(env.dead_stock?.rows, (r) => ({
        label: r.product_title, barValue: r.value_at_cost, valueText: fmtMoney(r.value_at_cost),
        sub: `${r.variant_title || ""} · ${t("analytics.module.pieces", { n: fmtCount(r.on_hand) })}${r.age_days != null ? ` · ${t("time.daysShort", { n: fmtCount(r.age_days) })}` : ""}` })) },
      day: { id: "day", rows: rowsOf(trend, (r) => ({
        label: dayLabel(r.date), barValue: r.net, valueText: fmtMoney(r.net),
        sub: t("analytics.module.orders", { n: fmtCount(r.orders) }) })) },
    };
    const related = (list) => list.map(([slug, label, value]) => ({ slug, label, value }));
    const base = { env: e, breakdowns: [], related: [], chart: daily("net", fmtMoney),
      headline: "—", headlineSub: null, delta: null, bridge: [], equation: null };
    // Calculation bridge from envelope extras — the same governed numbers,
    // shown as arithmetic (gross − returns = net) instead of repeating the
    // headline in chart + table + definition.
    const ns = env.net_sales || {};
    const moneyBridge = [
      [t("analytics.detail.bridge.gross"), fmtMoney(ns.gross)],
      [t("analytics.detail.bridge.returns"), num(ns.refunded) == null ? "—" : fmtMoney(-num(ns.refunded))],
      [t("analytics.detail.bridge.net"), fmtMoney(ns.value), true],
    ];
    const moneyEquation = ns.gross != null && ns.refunded != null
      ? `${fmtMoney(ns.gross)} − ${fmtMoney(ns.refunded)} = ${fmtMoney(ns.value)}` : null;
    switch (config.slug) {
      case "net-sales":
        return { ...base, headline: fmtMoney(e.value), bridge: moneyBridge,
          equation: moneyEquation,
          delta: <Delta current={e.value} previous={prev.net_sales?.value} orders={orders}
            prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} />,
          breakdowns: [breakdowns.channel, breakdowns.branch, breakdowns.category, breakdowns.day],
          related: related([["orders-aov", t("analytics.kpi.orders"), fmtCount(orders)],
            ["channels", t("analytics.module.channels"),
              channelLabel(env.channel_sales?.rows?.[0]?.channel || "—", lang)],
            ["returns", t("analytics.kpi.returns"), (tier === "sparse" || tier === "empty" ? fmtMoney(env.return_rate?.refunded) : fmtPct(env.return_rate?.value))]]) };
      case "profit": {
        const coverage = num(e.coverage);
        return { ...base, headline: fmtMoney(e.gross_profit),
          headlineSub: e.value != null ? t("analytics.kpi.margin", { value: fmtPct(e.value) })
            : coverage != null ? t("analytics.kpi.profitCoverage", { pct: Math.round(coverage) }) : null,
          delta: <Delta current={e.gross_profit} previous={prev.gross_margin?.gross_profit}
            orders={orders} prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} />,
          breakdowns: [breakdowns.category, breakdowns.profitable],
          related: related([["net-sales", t("analytics.kpi.net_sales"), fmtMoney(env.net_sales?.value)],
            ["products", t("analytics.module.mostProfitable"),
              fmtMoney(env.most_profitable?.rows?.[0]?.gross_profit)],
            ["returns", t("analytics.kpi.returns"), fmtMoney(env.return_rate?.refunded)]]) };
      }
      case "orders-aov":
        return { ...base, headline: fmtCount(e.value),
          bridge: [...moneyBridge,
            [t("analytics.detail.bridge.orders"), fmtCount(orders)],
            [t("analytics.detail.bridge.aov"), fmtMoney(env.aov?.value), true]],
          equation: orders ? `${fmtMoney(ns.value)} ÷ ${fmtCount(orders)} = ${fmtMoney(env.aov?.value)}` : null,
          headlineSub: `${t("analytics.kpi.aov")} ${fmtMoney(env.aov?.value)}`,
          chart: daily("orders", fmtCount),
          delta: <Delta current={e.value} previous={prevOrders} unit="count" orders={orders}
            prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} />,
          breakdowns: [breakdowns.channel, breakdowns.branch, breakdowns.day],
          related: related([["net-sales", t("analytics.kpi.net_sales"), fmtMoney(env.net_sales?.value)],
            ["channels", t("analytics.module.channels"),
              channelLabel(env.channel_sales?.rows?.[0]?.channel || "—", lang)],
            ["busy-hours", t("analytics.module.busyHours"), fmtCount(env.busy_hours?.n)]]) };
      case "returns":
        return { ...base, bridge: [...moneyBridge,
            [t("analytics.detail.bridge.returnedOf", {
              returned: fmtCount(e.returned_units), sold: fmtCount(e.n) }),
             fmtCount(e.returned_units)],
            [t("analytics.ov.returnsValue"),
             tier === "sparse" || tier === "empty" ? fmtMoney(e.refunded) : fmtPct(e.value), true]],
          equation: moneyEquation,
          headline: tier === "sparse" || tier === "empty"
            ? fmtMoney(e.refunded) : fmtPct(e.value),
          headlineSub: t("analytics.kpi.returnsOf", {
            returned: fmtCount(e.returned_units), sold: fmtCount(e.n) }),
          chart: daily("refunded", fmtMoney),
          delta: <Delta current={e.value} previous={prev.return_rate?.value} unit="pct" invert
            orders={orders} prevOrders={prevOrders} comparisonCode={comparisonCode} t={t} />,
          breakdowns: [breakdowns.reason, breakdowns.returnedProduct],
          related: related([["net-sales", t("analytics.kpi.net_sales"), fmtMoney(env.net_sales?.value)],
            ["size-colour", t("analytics.module.sizeColour"), fmtCount(env.size_curve?.n)],
            ["profit", t("analytics.kpi.profit"), fmtMoney(env.gross_margin?.gross_profit)]]) };
      case "channels":
        // Headline is net ITEM value (excl. shipping/tax); the money
        // bridge explains net SALES, a different number — showing it
        // here made the parts contradict the headline above them.
        return { ...base, headline: fmtMoney(e.value),
          bridge: [[t("analytics.ov.channelBasis"), fmtMoney(e.value), true],
            [t("analytics.detail.bridge.net"), fmtMoney(ns.value)]],
          equation: null,
          headlineSub: env.channel_sales?.rows?.[0] && num(env.channel_sales.rows[0].net_item_revenue) > 0
            ? `${channelLabel(env.channel_sales.rows[0].channel, lang)} ${fmtPct(env.channel_sales.rows[0].share_pct)}` : null,
          breakdowns: [breakdowns.channel],
          related: related([["net-sales", t("analytics.kpi.net_sales"), fmtMoney(env.net_sales?.value)],
            ["orders-aov", t("analytics.kpi.orders"), fmtCount(orders)],
            ["returns", t("analytics.kpi.returns"), (tier === "sparse" || tier === "empty" ? fmtMoney(env.return_rate?.refunded) : fmtPct(env.return_rate?.value))]]) };
      case "products":
        return { ...base, headline: env.best_sellers?.rows?.find((r) => (r.units || 0) > 0)?.title || "—",
          headlineSub: env.best_sellers?.rows?.find((r) => (r.units || 0) > 0)
            ? t("analytics.module.pieces", { n: fmtCount(env.best_sellers.rows.find((r) => (r.units || 0) > 0).units) }) : null,
          breakdowns: [breakdowns.product, breakdowns.profitable, breakdowns.category],
          related: related([["profit", t("analytics.kpi.profit"), fmtMoney(env.gross_margin?.gross_profit)],
            ["dead-stock", t("analytics.module.deadStock"), fmtMoney(env.dead_stock?.value)],
            ["size-colour", t("analytics.module.sizeColour"), fmtCount(env.size_curve?.n)]]) };
      case "dead-stock":
        return { ...base, headline: fmtMoney(e.value),
          bridge: [...(e.ageing_bands || []).filter((b) => b.band !== "30_59" && b.units > 0)
              .map((b) => [t(`analytics.module.ageing.${b.band}`, b.band), fmtMoney(b.value_at_cost)]),
            [t("analytics.module.locked", { value: "" }).trim(), fmtMoney(e.value), true],
            // 30–59 is shown as a memo, explicitly outside the headline
            // total, so the bridge parts visibly sum to it (E-35).
            ...((e.ageing_bands || []).filter((b) => b.band === "30_59" && b.units > 0)
              .map((b) => [`${t("analytics.module.ageing.30_59", b.band)} · ${t("analytics.module.ageingNotCounted", "غير محسوب في الإجمالي")}`, fmtMoney(b.value_at_cost)]))],
          headlineSub: t("analytics.module.pieces", { n: fmtCount(e.n) }),
          chart: { points: (e.ageing_bands || []).map((b) => ({
              label: t(`analytics.module.ageing.${b.band}`, b.band), value: b.value_at_cost, orders: b.units })),
            prev: [], format: fmtMoney },
          breakdowns: [breakdowns.ageing, breakdowns.deadProduct],
          related: related([["size-colour", t("analytics.module.sellThrough"), fmtPct(env.sell_through?.value)],
            ["products", t("analytics.module.bestSellers"), env.best_sellers?.rows?.find((r) => (r.units || 0) > 0)?.title || "—"],
            ["profit", t("analytics.kpi.profit"), fmtMoney(env.gross_margin?.gross_profit)]]) };
      case "size-colour":
        // Headline is sell-through, so definition/n/warnings are its too —
        // not size_curve's (E-35).
        return { ...base, env: env.sell_through || e, headline: fmtPct(env.sell_through?.value),
          // Denominator from the backend total: rows are a LIMIT-200
          // slice, so summing their on_hand understated "of {total}"
          // and disagreed with the % beside it past 200 variants.
          bridge: [[t("analytics.module.soldOf", { sold: fmtCount(env.sell_through?.n),
              total: fmtCount((env.sell_through?.n || 0) +
                (env.sell_through?.units_on_hand ??
                  (env.sell_through?.rows || []).reduce((sum, r) => sum + (r.on_hand || 0), 0))) }),
            fmtPct(env.sell_through?.value), true]],
          equation: null,
          headlineSub: t("analytics.module.soldOf", {
            sold: fmtCount(env.sell_through?.n),
            total: fmtCount((env.sell_through?.n || 0) +
              (env.sell_through?.units_on_hand ??
                (env.sell_through?.rows || []).reduce((s, r) => s + (r.on_hand || 0), 0))) }),
          breakdowns: [breakdowns.matrix, breakdowns.size, breakdowns.colour],
          related: related([["products", t("analytics.module.bestSellers"), env.best_sellers?.rows?.find((r) => (r.units || 0) > 0)?.title || "—"],
            ["dead-stock", t("analytics.module.deadStock"), fmtMoney(env.dead_stock?.value)],
            ["returns", t("analytics.kpi.returns"), (tier === "sparse" || tier === "empty" ? fmtMoney(env.return_rate?.refunded) : fmtPct(env.return_rate?.value))]]) };
      case "busy-hours":
        return { ...base, headline: fmtCount(e.n),
          headlineSub: t("analytics.module.receipts", { n: fmtCount(e.n) }),
          breakdowns: [breakdowns.team, breakdowns.branch].filter((b) => b.rows.length),
          related: related([["orders-aov", t("analytics.kpi.orders"), fmtCount(orders)],
            ["net-sales", t("analytics.kpi.net_sales"), fmtMoney(env.net_sales?.value)],
            ["channels", t("analytics.module.channels"),
              channelLabel(env.channel_sales?.rows?.[0]?.channel || "—", lang)]]) };
      default:
        return base;
    }
  }, [config, data, lang, tier, t]);

  if (!config) return <Navigate to="/analytics" replace />;
  if (status === "workspace-unavailable") return <WorkspaceUnavailableNotice onRetry={retry} />;

  const title = t(`analytics.detail.question.${config.slug}`, config.slug);
  const active = view?.breakdowns.find((b) => b.id === breakdownId) || view?.breakdowns[0];
  const basis = lang === "en"
    ? (view?.env?.basis_en || view?.env?.basis_ar || "")
    : (view?.env?.basis_label || view?.env?.basis_ar || "");
  const definition = lang === "en"
    ? (view?.env?.definition_en || view?.env?.definition_ar || "")
    : (view?.env?.definition_ar || "");

  const exportCsv = () => {
    if (!active) return;
    const rows = active.matrix
      ? (env.sell_through?.rows || []).map((r) => [
          `${r.product_title} · ${r.size || "—"} · ${r.colour || "—"}`,
          fmtPct(r.sell_through_pct), "",
          t("analytics.module.soldOf", { sold: fmtCount(r.units_sold),
            total: fmtCount((r.units_sold || 0) + (r.on_hand || 0)) })])
      : active.rows.map((r) => [r.label, r.valueText, r.shareText || "", r.sub || ""]);
    downloadText(`fihrist-${config.slug}-${period}.csv`, buildCsv({
      title, periodLabel: periodLabel(shownPeriod, t), basis,
      headers: [t("analytics.detail.table.name"), t("analytics.detail.table.value"),
        t("analytics.detail.table.share"), t("analytics.detail.table.n")],
      rows,
    }));
  };

  const exportImage = () => {
    if (!view) return;
    const pts = view.chart.points.filter((p) => num(p.value) != null);
    const esc = (v) => String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;").replaceAll('"', "&quot;");
    const max = Math.max(...pts.map((p) => num(p.value)), 1);
    const min = Math.min(...pts.map((p) => num(p.value)), 0);
    const span = max - min || 1;
    const W = 960, H = 540, base = H - 90;
    const slot = (W - 80) / Math.max(pts.length, 1);
    const bw = Math.max(2, Math.min(64, slot - 6));
    const zeroY = 110 + (max / span) * 340;
    const bars = pts.map((p, i) => {
      const v = num(p.value);
      const h = Math.max(2, (Math.abs(v) / span) * 340);
      const x = 40 + i * slot;
      const y = v >= 0 ? zeroY - h : zeroY;
      return `<rect x="${x}" y="${y}" width="${bw}" height="${h}" rx="4" fill="${v < 0 ? "#dc2626" : "#0f766e"}"/>` +
        `<text x="${x + bw / 2}" y="${v >= 0 ? y - 6 : y + h + 18}" font-size="15" text-anchor="middle" fill="#111">${esc(view.chart.format(p.value))}</text>` +
        `<text x="${x + bw / 2}" y="${base + 22}" font-size="13" text-anchor="middle" fill="#555">${esc(p.label)}</text>`;
    }).join("");
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}">` +
      `<rect width="${W}" height="${H}" fill="#ffffff"/>` +
      `<text x="${W - 40}" y="44" font-size="26" font-weight="bold" text-anchor="end" fill="#111">${esc(title)}</text>` +
      `<text x="${W - 40}" y="76" font-size="17" text-anchor="end" fill="#555">${esc(periodLabel(shownPeriod, t))} · ${esc(basis)}</text>` +
      `<line x1="40" x2="${W - 40}" y1="${zeroY}" y2="${zeroY}" stroke="#ccc"/>` +
      bars + `</svg>`;
    const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    const img = new Image();
    img.onerror = () => URL.revokeObjectURL(url);
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = W; canvas.height = H;
      canvas.getContext("2d").drawImage(img, 0, 0);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `fihrist-${config.slug}-${period}.png`;
        a.click();
        URL.revokeObjectURL(a.href);
      });
    };
    img.src = url;
  };

  return (
    <div className="animate-fade-in bg-background text-foreground">
      <nav aria-label={t("analytics.detail.back")} className="flex items-center gap-1 px-4 pt-4 text-[13px] lg:px-6">
        <Link to={`/analytics${periodSuffix}`} className="font-semibold text-primary hover:underline">
          {t("analytics.detail.back")}
        </Link>
        <ChevronRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
        <span className="text-muted-foreground">{title}</span>
      </nav>
      <h1 className="px-4 text-[20px] font-bold leading-snug lg:px-6">{title}</h1>
      <div className="px-4 lg:px-6"><PeriodBar period={period} custom={custom} setPeriod={setPeriod} data={data} /></div>

      {status === "error" && !data ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 border-y border-border rounded-2xl border border-border bg-card shadow-card p-4 text-[13px] text-muted-foreground">
          <span>{t("analytics.error")}</span>
          <button type="button" onClick={retry} className="font-semibold text-primary underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : !data || !view ? (
        <div className="grid gap-5" aria-busy="true">
          <div className="h-[84px] animate-pulse bg-card" />
          <div className="h-[360px] animate-pulse bg-card" />
          <span className="sr-only">{t("common.loading", "Loading…")}</span>
        </div>
      ) : (
        <>
        {stale || status === "error" ? (
          <p role="alert" className="border-y border-border rounded-2xl border border-border bg-card shadow-card px-3.5 py-2 text-[12.5px]">
            {t("analytics.stalePeriod")}{" "}
            <button type="button" onClick={retry} className="font-semibold text-primary underline">
              {t("common.retry", "Retry")}
            </button>
          </p>
        ) : null}
        <div className={cn("grid gap-5", status === "loading" && "opacity-60")}>
          <div className="grid grid-cols-2 gap-5 md:grid-cols-4">
            <div className="rounded-2xl border border-border bg-card shadow-card p-3 max-md:col-span-2">
              <span className="block truncate text-[12px] font-semibold text-muted-foreground">
                {periodLabel(shownPeriod, t)}{basis ? ` · ${basis}` : ""}
              </span>
              <span title={typeof view.headline === "string" ? view.headline : undefined}
                className="block truncate text-[24px] font-bold leading-tight tabular-nums">
                {view.headline}
              </span>
              {view.headlineSub ? (
                <span className="block text-[12px] text-muted-foreground">{view.headlineSub}</span>
              ) : null}
              <span className="mt-0.5 block">{view.delta}</span>
            </div>
            {view.related.map((r, i) => (
              <Link key={i} to={`/analytics/${r.slug}${periodSuffix}`}
                className="rounded-2xl border border-border bg-card shadow-card p-3 hover:bg-surface">
                <span className="block truncate text-[12px] font-semibold text-muted-foreground">{r.label}</span>
                <span className="block truncate text-[18px] font-bold tabular-nums">{r.value}</span>
              </Link>
            ))}
          </div>

          <Module title={(
            // The default chart is the NET SALES trend; under profit /
            // products / size-colour (and busy-hours below heatmap n)
            // titling it with the page question labelled net-sales bars
            // as profit/product/size numbers.
            ["profit", "products", "size-colour"].includes(config.slug)
            || (config.slug === "busy-hours" && (num(env.busy_hours?.n) ?? 0) < 30))
          ? `${t("analytics.card.net_sales.title")} — ${periodLabel(shownPeriod, t)}`
          : `${title} — ${periodLabel(shownPeriod, t)}`}>
            <div ref={chartRef}>
              {config.slug === "busy-hours" && (num(env.busy_hours?.n) ?? 0) >= 30 ? (
                <Heatmap rows={env.busy_hours.rows} lang={lang} t={t} />
              ) : tier === "empty" && config.slug !== "dead-stock" ? (
                <p role="status" className="py-6 text-center text-[12.5px] text-muted-foreground">
                  {t("analytics.chart.empty")}
                </p>
              ) : (
                <ColumnChart lang={lang} points={view.chart.points}
                  prevValues={tier === "sparse" ? [] : view.chart.prev}
                  annotations={data.annotations} height={tier === "full" || tier === "growing" ? 260 : 200} format={view.chart.format} t={t}
                  selected={selectedDay} onSelect={setSelectedDay}
                  partialLast={period !== "custom"} />
              )}
            </div>
            {selectedDay != null && view.chart.points[selectedDay] ? (
              <p className="mt-1 text-[12.5px] font-medium tabular-nums">
                {t("analytics.chart.dayDetail", {
                  day: view.chart.points[selectedDay].label,
                  value: view.chart.format(view.chart.points[selectedDay].value),
                  n: fmtCount(view.chart.points[selectedDay].orders) })}
              </p>
            ) : null}
          </Module>

          {view.breakdowns.length ? (
            <Module title={t(`analytics.detail.breakdown.${active?.id || "day"}`)}>
              <div className="mb-2 flex flex-wrap gap-3" role="group">
                {view.breakdowns.map((b, i) => (
                  <button key={`${b.id}-${i}`} type="button" aria-pressed={active === b}
                    onClick={() => setBreakdownId(b.id)}
                    className={cn("min-h-[36px] rounded-full px-3 py-1 text-[12.5px] font-semibold",
                      active === b ? "bg-primary text-primary-foreground"
                        : "border border-border text-muted-foreground hover:text-foreground")}>
                    {t(`analytics.detail.breakdown.${b.id}`, b.id)}
                  </button>
                ))}
              </div>
              {active?.matrix ? (
                <SizeColourMatrix rows={env.sell_through?.rows} t={t} />
              ) : (
                <RankedRows rows={active?.rows.slice(0, 20)} emptyText={t("analytics.module.empty")} />
              )}
            </Module>
          ) : null}

          {["net-sales", "orders-aov", "returns", "channels"].includes(config.slug)
            && data.orders?.length ? (
            <Module title={t("analytics.detail.ordersList")}>
              <RankedRows rows={data.orders.map((o) => ({
                  label: `#${o.number}`,
                  sub: `${o.placed_at ? dayLabel(o.placed_at.slice(0, 10)) : ""} · ${channelLabel(o.channel, lang)} · ${t("analytics.module.pieces", { n: fmtCount(o.units) })}`,
                  barValue: o.total, valueText: fmtMoney(o.total),
                }))} emptyText={t("analytics.module.empty")} />
              <p className="mt-1 text-[11.5px] text-muted-foreground">
                {t("analytics.detail.ordersTotalNote")}
                {orders > data.orders.length
                  ? ` ${t("analytics.module.orders", { n: fmtCount(orders) })}` : ""}
              </p>
            </Module>
          ) : null}

          <Module title={t("analytics.detail.howCalculated")}>
            {view.equation ? (
              <p className="mb-1.5 text-start text-[15px] font-bold tabular-nums" dir="ltr">{view.equation}</p>
            ) : null}
            {view.bridge?.length ? (
              <ul className="mb-2 max-w-md divide-y divide-border/60 text-[13px]">
                {view.bridge.map(([label, value, strong], i) => (
                  <li key={i} className={cn("flex items-center justify-between gap-3 py-1",
                    strong && "font-bold")}>
                    <span className={strong ? "" : "text-muted-foreground"}>{label}</span>
                    <span className="tabular-nums">{value}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            <div className="space-y-1 text-[12.5px] leading-relaxed text-muted-foreground">
              {definition ? <p dir="auto" className="text-start">{definition}</p> : null}
              {basis ? <p dir="auto" className="text-start font-medium text-foreground">{basis}</p> : null}
              <p className="tabular-nums">
                {/* n is units/receipts for these metrics, not orders:
                    "from {n} orders" under a margin was a false unit. */}
                {["gross_margin", "sell_through", "dead_stock", "return_rate", "best_sellers"]
                  .includes(view.env?.metric_id)
                  ? t("analytics.module.pieces", { n: fmtCount(view.env?.n) })
                  : view.env?.metric_id === "busy_hours"
                    ? t("analytics.module.receipts", { n: fmtCount(view.env?.n) })
                    : t("analytics.basedOn", { n: fmtCount(view.env?.n) })}
                {view.env?.coverage != null
                  ? ` · ${t("analytics.coverage", { pct: Math.round(num(view.env.coverage)) })}` : ""}
                {` · ${periodLabel(shownPeriod, t)}`}
              </p>
              {tier === "sparse" ? <p>{t("analytics.module.sparseList")}</p> : null}
              {[...new Set((view.env?.warnings || [])
                .map((w) => (typeof w === "string" ? w : w.message)).filter(Boolean))]
                .slice(0, 2).map((w, i) => <p key={i}>{w}</p>)}
            </div>
          </Module>

          <div className="flex flex-wrap gap-3 rounded-2xl border border-border bg-card shadow-card p-3">
            <Link to={`/sales-assistant?q=${encodeURIComponent(t(config.ask, title))}`}
              className="inline-flex items-center gap-3 rounded-lg bg-primary px-3.5 py-2.5 text-[13px] font-semibold text-primary-foreground">
              <MessageCircle className="h-4 w-4" aria-hidden="true" />
              {t("analytics.detail.ask")}
            </Link>
            <button type="button" onClick={exportCsv}
              className="inline-flex items-center gap-3 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3.5 py-2.5 text-[13px] font-semibold">
              <Download className="h-4 w-4" aria-hidden="true" />
              {t("analytics.detail.exportCsv")}
            </button>
            <button type="button" onClick={exportImage}
              className="inline-flex items-center gap-3 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3.5 py-2.5 text-[13px] font-semibold">
              <ImageDown className="h-4 w-4" aria-hidden="true" />
              {t("analytics.detail.exportImage")}
            </button>
          </div>
        </div>
        </>
      )}
    </div>
  );
}
