import React, { Suspense, lazy } from "react";
import { Link, useParams } from "react-router-dom";

// Detail page is its own lazy chunk; the overview route dispatches to it
// so the initial bundle carries no extra route code (budget margin ~31B).
const AnalyticsDetail = lazy(() => import("./AnalyticsDetail"));
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { channelLabel, fmtCount, fmtMoney, fmtPct, num, tierOf } from "@/components/analytics/dense";
import { PeriodBar, periodLabel, useAnalytics, usePeriodState } from "./analyticsShared";
import { AnalyticsSkeleton } from "@/components/PageSkeletons";
import { Card as DsCard, Notice, PageHeader, PageState } from "@/components/ds";
import "@/components/ds/ds.css";

/**
 * صفحة التحليلات — النموذج التفاعلي المعتمد (2026-12-09) حرفيًا:
 * عنوان + فلتر فترة مضغوط، شريط ملخص واحد بستة أرقام (P1 2026-12-16، كان 6 كروت مكررة)، ثم 9 كروت
 * كثيفة في شبكة 12 عمود (صافي المبيعات 6، الربح 3، الطلبات 3، والباقي
 * 4×3). كل كارت: رقم رئيسي + أعمدة/أشرطة + صفوف تفصيل + شريط «يعني
 * ايه» + فوتر (الفترة · من كام عملية) + «اسأل عن هذا». مفيش بانر إجابة
 * ولا رسم عملاق ولا أقسام متفرقة ولا خلفية دافية — رمادي محايد وكروت
 * بيضاء بحدود زي النموذج. الأرقام من خدمة المقاييس بنفس الأساس الموحّد
 * (صافي بعد المرتجعات)؛ النموذج كان بأرقام أساس قديم، التخطيط بس هو
 * اللي بيتنسخ.
 */
export default function Analytics() {
  const { metricId } = useParams();
  if (metricId) {
    return (
      <Suspense fallback={<div className="h-[360px] animate-pulse border border-[var(--ds-line)] bg-[var(--ds-surface)]" aria-busy="true" />}>
        <AnalyticsDetail />
      </Suspense>
    );
  }
  return <AnalyticsOverview />;
}

// Bars paint with ds tokens: teal action in light, the lighter teal in
// dark (a fixed hex was 2.94:1 on the dark card).
const TEAL = "var(--ds-action)";
const cardCls =
  "flex min-w-0 flex-col gap-3 rounded-[var(--ds-card-radius)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-4 py-3";
const mutCls = "text-[var(--ds-ink-muted)]";
const FOCUS =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";

// 24h numbers alone read ambiguous (21 = 9pm?): label with ص/م (AM/PM in EN via t keys absent -> Arabic suffix is shop language default; keep digits Latin).
export function hourLabel(h, lang) {
  const suffix = lang === "en" ? (h < 12 ? "am" : "pm") : (h < 12 ? "ص" : "م");
  return `${h % 12 || 12}${suffix}`;
}

function Rows({ rows }) {
  return (
    <div>
      {rows.filter(Boolean).map(([label, value], i) => (
        <div key={i} className={cn("flex items-center justify-between gap-3 py-0.5 text-[12.5px]",
          i > 0 && "border-t border-dashed border-[var(--ds-line)]")}>
          <span className="min-w-0 truncate" title={label}><bdi>{label}</bdi></span>
          <b className="shrink-0 tabular-nums">{value}</b>
        </div>
      ))}
    </div>
  );
}

function BarRow({ label, pct, value, color = TEAL }) {
  return (
    <div className="flex items-center gap-3 border-t border-dashed border-[var(--ds-line)] py-0.5 text-[12.5px] first:border-t-0">
      <span className="w-28 shrink-0 truncate" title={label}><bdi>{label}</bdi></span>
      <span aria-hidden="true" className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-[var(--ds-neutral-soft)]">
        <span className="block h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, pct ?? 0))}%`, background: color }} />
      </span>
      <b className="shrink-0 tabular-nums">{value}</b>
    </div>
  );
}

function MiniBars({ values, startLabel, endLabel }) {
  const vals = (values || []).map((v) => num(v) ?? 0);
  const max = Math.max(...vals, 1);
  return (
    <div>
      <div role="img" aria-label={`${startLabel ?? ""} – ${endLabel ?? ""}: ${vals.map((v) => Math.round(v)).join(", ")}`}
        className="flex h-16 items-end gap-1" dir="ltr">
        {vals.map((v, i) => (
          <span key={i} className="min-w-0 flex-1 rounded-t"
            style={{ height: Math.max(6, (v / max) * 64), background: v > 0 ? TEAL : "var(--ds-neutral-soft)" }} />
        ))}
      </div>
      <div className={cn("mt-0.5 flex justify-between text-[11.5px]", mutCls)}>
        <span>{startLabel}</span><span>{endLabel}</span>
      </div>
    </div>
  );
}

function Card({ title, note, big, meaning, n, period, t, detailHref, askHref, span, children }) {
  return (
    <section className={cn(cardCls, span)}>
      <h3 className="flex items-baseline justify-between gap-3 text-[13px] font-bold text-[var(--ds-ink)]">
        <Link to={detailHref} className={`min-w-0 truncate hover:text-[var(--ds-action-soft-ink)] hover:underline ${FOCUS}`}>{title}</Link>
        {note ? <span className={cn("shrink-0 text-[11px] font-normal", mutCls)}>{note}</span> : null}
      </h3>
      {big != null ? <div className="text-2xl font-extrabold leading-tight tabular-nums">{big}</div> : null}
      {children}
      {meaning ? (
        <p className="rounded-[var(--ds-radius-md)] bg-[var(--ds-action-soft)] px-2.5 py-1.5 text-[12.5px] leading-relaxed">{meaning}</p>
      ) : null}
      <div className={cn("mt-auto flex items-center justify-between gap-3 border-t border-[var(--ds-line)] pt-1.5 text-[11px]", mutCls)}>
        <span className="tabular-nums">{t("analytics.ov.footer", { period: periodLabel(period, t), n: fmtCount(n) })}</span>
        <Link to={askHref} className={`shrink-0 font-semibold text-[var(--ds-action-soft-ink)] hover:underline ${FOCUS}`}>
          {t("analytics.askAbout")}
        </Link>
      </div>
    </section>
  );
}

const SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "XXXL"];
const CANONICAL_CHANNELS = ["pos", "whatsapp", "instagram", "messenger"];

function AnalyticsOverview() {
  const t = useT();
  const { period, custom, setPeriod } = usePeriodState();
  const { status, data, retry, lang, stale, dataPeriod } = useAnalytics(period, custom);
  // Labels follow the data on screen, not the requested period: while a
  // new/invalid period is pending the old numbers keep their own name.
  const shownPeriod = stale && dataPeriod ? dataPeriod.period : period;
  const shownCustom = stale && dataPeriod ? dataPeriod.custom : custom;

  if (status === "workspace-unavailable") return <WorkspaceUnavailableNotice onRetry={retry} />;

  const env = data?.env || {};
  const prev = data?.previous || {};
  const ordersRaw = num(env.orders_count?.value);
  const orders = ordersRaw ?? 0;
  const tier = tierOf(orders);
  const sparse = tier === "sparse" || tier === "empty";
  const net = num(env.net_sales?.value);
  const prevNet = num(prev.net_sales?.value);
  const popPct = num(env.period_over_period?.value);
  const margin = env.gross_margin || {};
  const coverage = num(margin.coverage);
  const profitSetup = margin.gross_profit == null && coverage != null && coverage < 80;
  const profit = profitSetup ? null : num(margin.gross_profit);
  const returns = env.return_rate || {};
  const dead = env.dead_stock || {};
  const trend = env.net_sales_trend?.rows || [];
  const detailHref = (slug) => `/analytics/${slug}?period=${shownPeriod}` +
    (shownPeriod === "custom" && shownCustom.since ? `&since=${shownCustom.since}&until=${shownCustom.until}` : "");
  const askHref = (key) => `/sales-assistant?q=${encodeURIComponent(t(key))}`;
  const meaning = (id) => t(`analytics.ov.meaning.${id}.${sparse ? "sparse" : "rich"}`);
  // Meaning strips must never state something the data contradicts: each
  // strip is gated on the fact it asserts, or swapped for a true one.
  const sellingChannels = () => channels.filter((c) => c.value > 0);
  const meaningFor = (id) => {
    if (id === "channels") {
      const selling = sellingChannels();
      if (!selling.length) return t("analytics.ov.meaning.channelsNone");
      if (selling.length === 1) {
        return selling[0].code === "pos"
          ? meaning("channelsSingle")
          : t("analytics.ov.meaning.channelsSingleOther");
      }
      return t("analytics.ov.meaning.channels.rich");
    }
    if (id === "returns") {
      if (!(returns.returned_units > 0) && !(num(returns.refunded) > 0)) {
        return t("analytics.ov.meaning.returnsNone");
      }
      const unrecorded = (returns.by_reason || [])
        .some((r) => r.reason === "غير مسجل" && r.units > 0);
      if (sparse && !unrecorded) return t("analytics.ov.meaning.returnsRecorded");
      return meaning("returns");
    }
    if (id === "sell") {
      return num(dead.value) > 0 || (dead.n ?? 0) > 0
        ? meaning("sell") : t("analytics.ov.meaning.sellNone");
    }
    if (id === "best") {
      const sellers = (env.best_sellers?.rows || []).filter((r) => (r.units || 0) > 0).length;
      if (!sellers) return t("analytics.ov.meaning.bestNone");
      if (sellers > 1) return t("analytics.ov.meaning.best.rich");
      return meaning("best");
    }
    if (id === "profit" && profit == null) return null;
    if (id === "orders" && orders === 0) return null;
    return meaning(id);
  };

  // Channels: canonical four always (zero rows included, prototype), plus
  // any other channel that actually sold — never invent a sale.
  const channelByCode = new Map((env.channel_sales?.rows || []).map((r) => [r.channel, r]));
  const channelCodes = [...CANONICAL_CHANNELS,
    ...[...channelByCode.keys()].filter((c) => !CANONICAL_CHANNELS.includes(c))];
  const channels = channelCodes.map((code) => {
    const r = channelByCode.get(code) || {};
    // No row = no recorded sales for that channel; when the whole
    // envelope is missing that is unknown, not a measured zero.
    const hasEnvelope = Boolean(env.channel_sales);
    return { code, label: channelLabel(code, lang),
      value: num(r.net_item_revenue) ?? (hasEnvelope ? 0 : null),
      share: num(r.share_pct), orders: num(r.orders) };
  }).sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
  const bestChannel = channels[0];
  const posOrders = num(channelByCode.get("pos")?.orders);

  const kpis = [
    { slug: "net-sales", label: t("analytics.kpi.net_sales"), value: fmtMoney(net),
      // popPct is the server owner's gated verdict (null under the
      // 20-order gate); no second browser-side threshold.
      sub: popPct != null
        ? `${popPct >= 0 ? "▲" : "▼"} ${fmtPct(Math.abs(popPct))} ${t("analytics.delta.vsPrevious")}`
        : t("analytics.ov.prevValue", { value: fmtMoney(prevNet) }),
      // Colour only a real delta %: colouring the previous-period
      // value itself read as a verdict the sparse data cannot support.
      cls: popPct != null
        ? (popPct >= 0 ? "text-[var(--ds-success)]" : "text-[var(--ds-danger)]")
        : undefined },
    { slug: "orders-aov", label: t("analytics.kpi.orders"), value: fmtCount(ordersRaw),
      sub: t("analytics.ov.aovSub", { value: fmtMoney(env.aov?.value) }) },
    { slug: "profit", label: t("analytics.ov.profit"), value: profitSetup ? "—" : fmtMoney(profit),
      sub: profitSetup ? t("analytics.kpi.profitSetup")
        : margin.value != null ? t("analytics.ov.marginSub", { value: fmtPct(margin.value) })
        : coverage != null ? t("analytics.kpi.profitCoverage", { pct: Math.round(coverage) }) : null },
    { slug: "returns", label: t("analytics.kpi.returns"), value: fmtMoney(returns.refunded),
      sub: returns.value != null ? t("analytics.ov.returnsSub", { value: fmtPct(returns.value) }) : null,
      cls: num(returns.refunded) > 0 ? "text-[var(--ds-danger)]" : undefined },
    { slug: "dead-stock", label: t("analytics.ov.dead"),
      value: (dead.n ?? 0) > 0 && !(num(dead.value) > 0) ? "—" : fmtMoney(dead.value),
      sub: (dead.n ?? 0) > 0 && !(num(dead.value) > 0)
        ? t("analytics.ov.deadUncosted", { n: fmtCount(dead.n) })
        : !(num(dead.value) > 0) && !(dead.n > 0)
          ? t("analytics.ov.deadNone")
          : env.sell_through?.value != null
            ? t(sparse ? "analytics.ov.movingSub" : "analytics.ov.movingSubRich",
              { value: fmtPct(env.sell_through.value) }) : null,
      cls: num(dead.value) > 0 ? "text-[var(--ds-warning)]" : undefined },
    { slug: "channels", label: t("analytics.ov.bestChannel"),
      value: bestChannel && (bestChannel.value ?? 0) > 0
        ? (bestChannel.code === "pos" ? t("analytics.ov.shop") : bestChannel.label) : "—",
      sub: bestChannel && (bestChannel.value ?? 0) > 0 && bestChannel.share != null ? t("analytics.ov.ofNet", { value: fmtPct(bestChannel.share) }) : null },
  ];

  // Axis ends are the trend's real first/last merchant days: labelling
  // a custom past range (or "today", one bar) as ending "today" put a
  // date on the chart the data never claimed.
  const startLabel = trend[0]?.date || t("analytics.ov.fromPeriod", { period: periodLabel(shownPeriod, t) });
  const endLabel = trend[trend.length - 1]?.date || t("analytics.period.today");
  const topCategory = !sparse && margin.rows?.length
    ? [...margin.rows].sort((a, b) => (num(b.margin_pct) ?? 0) - (num(a.margin_pct) ?? 0))[0] : null;

  // Per-product sell-through is aggregated by the server owner over
  // every variant (sell_through.by_product, ranked there); summing
  // the LIMIT-200 display rows here was silently partial past 200
  // variants and rendered negative rates the owner refuses as null.
  const sellByProduct = (env.sell_through?.by_product || []).slice(0, 4).map((r) => ({
    label: r.label, sold: r.units_sold || 0,
    total: (r.units_sold || 0) + (r.on_hand || 0),
    pct: num(r.sell_through_pct),
  }));
  const deadRows = dead.rows || [];
  const deadRest = Math.max(0, (num(dead.value) ?? 0) - (num(deadRows[0]?.value_at_cost) ?? 0));
  const weeksRows = env.weeks_of_supply?.rows || [];
  // "Longest cover" over EVERY stocked variant (backend totals), not
  // the LIMIT-50 rows slice the card happens to carry.
  const weeksEnv = env.weeks_of_supply || {};
  const weeksLabel = weeksEnv.any_not_selling
    ?? weeksRows.some((r) => r.state === "not_selling" && (r.on_hand || 0) > 0)
    ? t("analytics.ov.weeksOverYear")
    : weeksEnv.max_weeks_of_supply != null
      ? t("analytics.ov.weeks", { n: fmtCount(num(weeksEnv.max_weeks_of_supply)) })
      : weeksRows.length
        ? t("analytics.ov.weeks", { n: fmtCount(Math.max(...weeksRows.map((r) => num(r.weeks_of_supply) ?? 0))) })
        : null;

  const sizes = [...(env.size_curve?.by_size || [])]
    .sort((a, b) => {
      const ia = SIZE_ORDER.indexOf(a.label); const ib = SIZE_ORDER.indexOf(b.label);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || (b.units_sold || 0) - (a.units_sold || 0);
    }).slice(0, 6);
  const colours = [...(env.size_curve?.by_colour || [])]
    .sort((a, b) => (b.units_sold || 0) - (a.units_sold || 0)).slice(0, 4);
  const sizeMax = Math.max(...sizes.map((s) => s.units_sold || 0), 0);

  const hourMap = new Map();
  for (const r of env.busy_hours?.rows || []) {
    hourMap.set(r.hour, (hourMap.get(r.hour) || 0) + (r.receipts || 0));
  }
  const hourFrom = Math.min(10, ...hourMap.keys());
  const hourTo = Math.max(21, ...hourMap.keys());
  const hours = Array.from({ length: hourTo - hourFrom + 1 }, (_, i) => hourFrom + i);
  const hourMax = Math.max(...hourMap.values(), 1);
  const branchTotal = (env.branch_performance?.rows || [])
    .reduce((s, r) => s + (num(r.sales) ?? 0), 0);

  const cardProps = (slug, askKey, n) => ({
    detailHref: detailHref(slug), askHref: askHref(askKey), n, period: shownPeriod, t,
  });

  return (
    <div data-density="ledger" className="analytics-proto flex w-full flex-col gap-3 text-[var(--ds-ink)]">
      <PageHeader
        title={t("analytics.title")}
        actions={<PeriodBar bare period={period} custom={custom} setPeriod={setPeriod} data={data} />}
      />

      {status === "error" && !data ? (
        <DsCard style={{ padding: 16 }}>
          <PageState
            kind="error"
            title={t("analytics.error")}
            action={{ label: t("common.retry", "Retry"), onClick: retry }}
          />
        </DsCard>
      ) : !data ? (
        // Same skeleton the route Suspense fallback showed while this
        // chunk downloaded (PageSkeletons): 6 KPI + all 9 cards at final
        // spans with grey bars — one loading stage, no empty-white-card
        // stage and no second jump when the data lands.
        <div>
          <AnalyticsSkeleton chrome={false} />
          <span className="sr-only">{t("common.loading", "Loading…")}</span>
        </div>
      ) : (
        <div className={cn("flex flex-col gap-3", status === "loading" && "opacity-60")} aria-busy={status === "loading" || undefined}>
          {stale || status === "error" ? (
            <Notice tone="warning" action={{ label: t("common.retry", "Retry"), onClick: retry }}>
              {t("analytics.stalePeriod")}
            </Notice>
          ) : null}
          {/* نظرة عامة مضغوطة (P1 2026-12-16): الملخص الكامل من أول نظرة
              في شريط واحد، لا ستة كروت تكرر أرقام الكروت التسعة أسفلها.
              كل رقم رابط لصفحته التفصيلية كما كان. */}
          <div
            data-testid="analytics-summary-strip"
            className="grid grid-cols-2 divide-[var(--ds-line)] overflow-hidden rounded-[var(--ds-card-radius)] border border-[var(--ds-line)] bg-[var(--ds-surface)] sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-x-reverse"
            role="group" aria-label={t("analytics.title")}
          >
            {kpis.map((k) => (
              <Link key={k.slug + k.label} to={detailHref(k.slug)}
                className={`min-w-0 px-4 py-2.5 hover:bg-[var(--ds-surface-subtle)] ${FOCUS}`}>
                <small className={cn("block truncate text-[11px]", mutCls)}>{k.label}</small>
                <b className="block truncate text-[17px] font-bold leading-7 tabular-nums">{k.value}</b>
                <span className={cn("block truncate text-[11px] leading-4", k.cls || mutCls)} title={k.sub || undefined}>{k.sub || "\u00a0"}</span>
              </Link>
            ))}
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-12">
            <Card span="sm:col-span-2 lg:col-span-6" title={t("analytics.card.net_sales.title")}
              note={t("analytics.ov.netBasis")} big={fmtMoney(net)} meaning={meaningFor("net")}
              {...cardProps("net-sales", "analytics.card.net_sales.ask", ordersRaw)}>
              <MiniBars values={trend.map((r) => r.net)} startLabel={startLabel} endLabel={endLabel} />
              <Rows rows={[
                [t("analytics.ov.grossBeforeReturns"), fmtMoney(env.net_sales?.gross)],
                [t("analytics.kpi.returns"), (returns.refunded ?? env.net_sales?.refunded) == null ? "—" : `−${fmtMoney(returns.refunded ?? env.net_sales?.refunded)}`],
                [t("analytics.ov.discounts"), fmtMoney(env.net_sales?.discounts)],
                [t("analytics.ov.net"), fmtMoney(net)],
              ]} />
            </Card>

            <Card span="lg:col-span-3" title={t("analytics.card.gross_profit.title")}
              big={profitSetup ? "—" : fmtMoney(profit)} meaning={meaningFor("profit")}
              {...cardProps("profit", "analytics.card.gross_profit.ask", ordersRaw)}>
              <Rows rows={[
                [t("analytics.ov.margin"), fmtPct(margin.value)],
                [t("analytics.ov.costCoverage"), coverage != null
                  ? t("analytics.ov.coverageOfPieces", { value: fmtPct(coverage) }) : "—"],
                [t("analytics.ov.profitPerInvoice"),
                  profit != null && orders > 0 ? fmtMoney(profit / orders) : "—"],
                topCategory ? [t("analytics.ov.topMarginCategory"),
                  `${topCategory.label} ${fmtPct(topCategory.margin_pct)}`] : null,
              ]} />
            </Card>

            <Card span="lg:col-span-3" title={t("analytics.card.orders_aov.title")}
              big={<>{fmtCount(ordersRaw)} <small className={cn("text-[12px] font-normal", mutCls)}>{t("analytics.ov.orderUnit")}</small></>}
              meaning={meaningFor("orders")}
              {...cardProps("orders-aov", "analytics.card.orders_aov.ask", ordersRaw)}>
              <MiniBars values={trend.map((r) => r.orders)} startLabel={startLabel} endLabel={endLabel} />
              <Rows rows={[
                [t("analytics.ov.aovNet"), fmtMoney(env.aov?.value)],
                [t("analytics.ov.piecesPerOrder"),
                  env.upt?.value != null ? String(Math.round(num(env.upt.value) * 10) / 10) : "—"],
                [t("analytics.ov.posInvoices"), fmtCount(posOrders)],
                [t("analytics.ov.online"), ordersRaw != null && posOrders != null && ordersRaw - posOrders >= 0 ? fmtCount(ordersRaw - posOrders) : "—"],
              ]} />
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.card.channel_split.title")}
              note={t("analytics.ov.channelBasis")}
              meaning={meaningFor("channels")}
              {...cardProps("channels", "analytics.card.channel_split.ask", ordersRaw)}>
              <div>
                {channels.slice(0, 6).map((c) => (
                  <BarRow key={c.code} label={c.label} pct={c.share ?? 0}
                    value={<>{fmtMoney(c.value)} <span className={cn("text-[11.5px] font-normal", mutCls)}>{(c.value ?? 0) > 0 ? fmtPct(c.share) : "—"}</span></>} />
                ))}
                {channels.length > 6 ? (() => {
                  const rest = channels.slice(6);
                  const restValue = rest.some((c) => c.value == null) ? null : rest.reduce((sum, c) => sum + c.value, 0);
                  const restShare = rest.reduce((sum, c) => sum + (c.share ?? 0), 0);
                  return (
                    <BarRow label={t("analytics.chart.other")} pct={restShare}
                      value={<>{fmtMoney(restValue)} <span className={cn("text-[11.5px] font-normal", mutCls)}>{restValue > 0 ? fmtPct(restShare) : "—"}</span></>} />
                  );
                })() : null}
              </div>
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.kpi.returns")}
              note={t("analytics.ov.returnsBasis")} big={fmtPct(returns.value)} meaning={meaningFor("returns")}
              {...cardProps("returns", "analytics.card.returns.ask", ordersRaw)}>
              <Rows rows={[
                [t("analytics.ov.returnsValue"), fmtMoney(returns.refunded)],
                [t("analytics.ov.returnedPieces"), t("analytics.ov.returnedOf",
                  { returned: fmtCount(returns.returned_units), sold: fmtCount(returns.n) })],
                ...(returns.by_reason || []).slice(0, 2).map((r) => [
                  r.reason === "غير مسجل" ? t("analytics.ov.noReason") : r.reason,
                  t("analytics.module.pieces", { n: fmtCount(r.units) }),
                ]),
                [t("analytics.ov.codRefusal"),
                  env.cod_refusal_rate?.value == null
                    ? t("analytics.ov.notRecordedYet") : fmtPct(env.cod_refusal_rate.value)],
              ]} />
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.card.sell_through.title")}
              note={t("analytics.module.sellThrough")} meaning={meaningFor("sell")}
              {...cardProps("dead-stock", "analytics.card.sell_through.ask", dead.n ?? ordersRaw)}>
              {!sellByProduct.length && !deadRows.length ? (
                <p role="status" className={cn("py-3 text-[12.5px]", mutCls)}>{t("analytics.module.empty")}</p>
              ) : null}
              <div>
                {sellByProduct.map((r) => (
                  <BarRow key={r.label} label={r.label} pct={r.pct}
                  value={`${fmtPct(r.pct)} · ${fmtCount(r.sold)}/${fmtCount(r.total)}`}
                    color={r.pct == null ? "var(--ds-ink-muted)" : r.pct >= 50 ? TEAL : r.pct >= 15 ? "var(--ds-warning)" : "var(--ds-danger)"} />
                ))}
              </div>
              <Rows rows={[
                deadRows[0] ? [deadRows[0].product_title, fmtMoney(deadRows[0].value_at_cost)] : null,
                (dead.total_balances ?? deadRows.length) > 1 ? [t("analytics.ov.moreDead", { n: fmtCount((dead.total_balances ?? deadRows.length) - 1) }),
                  fmtMoney(deadRest)] : null,
                weeksLabel ? [t("analytics.ov.weeksOfSupply"), weeksLabel] : null,
              ]} />
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.card.size_colour_mover.title")}
              meaning={meaningFor("size")}
              {...cardProps("size-colour", "analytics.card.size_colour_mover.ask", env.size_curve?.n ?? ordersRaw)}>
              {sizeMax === 0 && !colours.some((c) => (c.units_sold || 0) > 0) ? (
                <p role="status" className={cn("py-3 text-[12.5px]", mutCls)}>{t("analytics.module.empty")}</p>
              ) : null}
              <div className={cn("text-[11.5px]", mutCls)}>{t("analytics.ov.sizesNote")}</div>
              <div className="flex flex-wrap gap-3">
                {sizes.filter((s) => (s.units_sold || 0) > 0).map((s) => (
                  <span key={JSON.stringify(s.label ?? null)} className={cn("rounded-[var(--ds-radius-md)] px-2 py-1 text-center text-[12px] tabular-nums",
                    (s.units_sold || 0) === sizeMax && sizeMax > 0
                      ? "bg-[var(--ds-action)] text-[var(--ds-action-ink)]" : "bg-[var(--ds-neutral-soft)]")}>
                    <b className="block text-[14px]"><bdi>{s.label ?? t("analytics.unrecorded")}</bdi></b>
                    {t("analytics.module.pieces", { n: fmtCount(s.units_sold) })}
                  </span>
                ))}
              </div>
              <div className={cn("text-[11.5px]", mutCls)}>{t("analytics.ov.colours")}</div>
              <div className="flex flex-wrap gap-3">
                {colours.filter((c) => (c.units_sold || 0) > 0).map((c) => (
                  <span key={JSON.stringify(c.label ?? null)} className="rounded-[var(--ds-radius-md)] bg-[var(--ds-neutral-soft)] px-2 py-1 text-center text-[12px] tabular-nums">
                    <b className="block text-[14px]"><bdi>{c.label ?? t("analytics.unrecorded")}</bdi></b>
                    {t("analytics.module.pieces", { n: fmtCount(c.units_sold) })}
                  </span>
                ))}
              </div>
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.ov.bestVsProfit")}
              meaning={meaningFor("best")}
              {...cardProps("products", "analytics.card.gross_profit.ask", ordersRaw)}>
              {!(env.best_sellers?.rows || []).some((r) => (r.units || 0) > 0) && !(env.most_profitable?.rows || []).some((r) => num(r.gross_profit) > 0) ? (
                <p role="status" className={cn("py-3 text-[12.5px]", mutCls)}>{t("analytics.module.empty")}</p>
              ) : null}
              <div className={cn("text-[11.5px]", mutCls)}>{t("analytics.ov.sellsMost")} · {t("analytics.ov.bestBasis")}</div>
              <Rows rows={(env.best_sellers?.rows || []).filter((r) => (r.units || 0) > 0).slice(0, 3).map((r) => [
                r.title, `${t("analytics.module.pieces", { n: fmtCount(r.units) })} · ${fmtMoney(r.net_revenue)}`])} />
              <div className={cn("text-[11.5px]", mutCls)}>{t("analytics.ov.earnsMost")}</div>
              <Rows rows={(env.most_profitable?.rows || []).filter((r) => num(r.gross_profit) > 0).slice(0, 3).map((r) => [
                r.title, t("analytics.ov.profitValue", { value: fmtMoney(r.gross_profit) })])} />
            </Card>

            <Card span="lg:col-span-4" title={t("analytics.ov.busyTeam")}
              meaning={meaningFor("busy")}
              {...cardProps("busy-hours", "analytics.card.orders_aov.ask", ordersRaw)}>
              <div className="grid gap-0.5" dir="ltr"
                style={{ gridTemplateColumns: `repeat(${hours.length}, minmax(0,1fr))` }}>
                {hours.map((h) => {
                  const v = hourMap.get(h) || 0;
                  return (
                    <span key={h} title={`${hourLabel(h, lang)}:00 — ${v}`}
                      className={cn("flex h-6 items-end justify-center overflow-hidden rounded pb-0.5 text-[11px] leading-none tabular-nums",
                        v ? "text-[var(--ds-ink)]" : cn("bg-[var(--ds-neutral-soft)]", mutCls))}
                      style={v ? { background: `color-mix(in srgb, var(--ds-action) ${Math.round((0.15 + (v / hourMax) * 0.7) * 100)}%, transparent)` } : undefined}>
                      {hourLabel(h, lang)}
                    </span>
                  );
                })}
              </div>
              <Rows rows={[
                ...(env.cashier_performance?.rows || []).slice(0, 2).map((r) => [
                  r.cashier_name || t("analytics.ov.cashier"),
                  `${t("analytics.module.receipts", { n: fmtCount(r.receipts) })} · ${fmtMoney(r.sales)}`]),
                ...(env.branch_performance?.rows || []).slice(0, 2).map((r) => [
                  r.branch_name || "—",
                  branchTotal > 0 ? fmtPct((num(r.sales) / branchTotal) * 100) : "—"]),
              ]} />
              <p className={cn("text-[11px]", mutCls)}>{t("analytics.basis.gross")}</p>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
