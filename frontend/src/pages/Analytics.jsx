import React, { useState, useMemo } from "react";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";
import { Link } from "react-router-dom";
import {
  TrendingUp,
  ShoppingBag,
  Users,
  Clock,
  Package,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
  CreditCard,
  MessageCircle,
  Award,
  Percent,
} from "lucide-react";
import { PageHeader, SectionCard } from "@/components/dashboard/ui";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { formatCurrency } from "@/lib/dashboardData";
import useSalesStats, { refundRatePct } from "@/hooks/useSalesStats";
import { useI18n, useOptionalLang, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

function UnifiedChartTooltip({ active, payload, label, metric }) {
  const lang = useOptionalLang();
  if (!active || !payload?.length) return null;
  const p = payload[0];
  const value = p?.value ?? 0;

  return (
    <div className="rounded-xl border border-border bg-popover shadow-xl px-3.5 py-2.5 text-[12px]">
      <div className="text-[11px] text-muted-foreground mb-1.5 font-medium">{label}</div>
      <div className="flex items-center gap-2">
        <span className="h-2.5 w-2.5 rounded-full bg-primary" />
        <span className="text-muted-foreground">{p.name || metric}:</span>
        <span className="font-bold text-foreground tabular-nums ml-auto text-[13px]">
          {metric === "orders" ? (lang === "ar" ? `${value} طلب` : `${value} orders`) : formatCurrency(value)}
        </span>
      </div>
    </div>
  );
}

export default function Analytics() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const live = useSalesStats();

  // Active sub-page tab:
  // overview (الملخص والأداء المالي) | products (المنتجات والأصناف) | channels (أداء القنوات) | customers (سلوك العملاء) | shifts (الكاشير والتشغيل)
  const [activeTab, setActiveTab] = useState("overview");

  // Single Master Chart Metric Toggle:
  // revenue | orders | aov — only metrics measured from the shop's own sales
  const [chartMetric, setChartMetric] = useState("revenue");

  const trendData = live?.trend || [];
  // While the overview is still loading the numbers below are UNKNOWN, not
  // zero: `live` is already truthy once the dashboard resolves (the overview
  // is still in flight, `overviewLoading: true`, `netSales: null`), so gating
  // on `live` alone made the page flash "EGP 0" on every visit — and a fake
  // 0 on error, while the chart on the same page correctly shows error +
  // Retry. Gate every render on the numbers existing instead (the same
  // `netSales == null ? "—" : …` pattern BusinessPulse uses). Keep the
  // `?? 0` defaults for the derived maths.
  const numbersReady = live?.netSales != null;
  const statsError = live?.dashboardError || live?.overviewError || "";
  const retryStats = live?.dashboardError ? live.retryDashboard : live?.retryOverview;
  const netSales = live?.netSales ?? 0;
  const ordersCount = live?.orders ?? 0;
  const aov = ordersCount > 0 ? netSales / ordersCount : 0;
  // The return rate is measured from the same 30-day window the page reports on:
  // refunded / gross. It used to be a hard-coded 2.1% while the till's own figures said
  // ~24%, so the card contradicted the returns the shop could see. No sales yet means
  // no rate at all — never a reassuring-looking zero.
  const grossRevenue = live?.grossRevenue ?? 0;
  const refundedAmount = live?.refundedAmount ?? 0;
  const refundRate = refundRatePct(grossRevenue, refundedAmount);

  // The low-stock card used to be hard-coded text claiming shortages on every
  // visit, while the inventory page — reading the same StockViewService.summary
  // aggregate behind GET /analytics/dashboard — said 0 low / 0 out. Drive the
  // card from that same count (live.lowStock / live.outOfStock, the counts the
  // dashboard's NeedsAttention section already uses) so the two screens cannot
  // disagree: unknown while the dashboard is still loading or failed, an
  // all-clear when both bands are zero, and the alert with real counts only
  // when something is actually low or out.
  const lowStock = live?.lowStock ?? null;
  const outOfStock = live?.outOfStock ?? null;
  const stockKnown = lowStock != null && outOfStock != null;
  // Band order mirrors the inventory page's own hint: out first, then low.
  const stockBands = [];
  if (outOfStock > 0) {
    stockBands.push(isAr ? `${outOfStock} صنفاً نفد تماماً` : `${outOfStock} out of stock`);
  }
  if (lowStock > 0) {
    stockBands.push(isAr ? `${lowStock} صنفاً على وشك النفاد` : `${lowStock} approaching reorder level`);
  }

  // Map master chart data according to selected metric
  const masterChartData = useMemo(() => {
    return trendData.map((d) => {
      const rev = Number(d.revenue || 0);
      const ord = Number(d.orders || 0);
      const itemAov = ord > 0 ? Math.round(rev / ord) : 0;

      let val = rev;
      if (chartMetric === "orders") val = ord;
      else if (chartMetric === "aov") val = itemAov;

      return {
        label: d.label,
        value: val,
        rawRevenue: rev,
        rawOrders: ord,
      };
    });
  }, [trendData, chartMetric]);

  // Channel split only when the backend measured it (revenue_by_source).
  // No fallback shares: inventing a 55/25/12/8 split presented as this
  // shop's channels is exactly how an owner stops trusting every number.
  const sources = Array.isArray(live?.sources) ? live.sources : null;

  // A refused workspace scope must show the picker state here too, not
  // silent zeros: useSalesStats suppresses the 403 for every consumer and
  // only the dashboard checked workspaceUnavailable, so this page rendered
  // 0 sales / 0 orders as if the shop had simply sold nothing. The guard
  // sits after every hook, so the hooks order never changes.
  if (live?.workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={live.retryDashboard} />;
  }

  return (
    <div className="space-y-6 animate-fade-in text-foreground">
      <PageHeader
        title={isAr ? "مركز التحليلات الشامل" : t("analytics.title")}
        subtitle={isAr ? "قراءة رقمية وتحليل عملي مبسط لأداء متجرك ومبيعاتك وقنواتك دون تعقيدات." : t("analytics.subtitle")}
      />

      {/* Analytics Sub-Pages / Navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3 text-[13px] font-medium">
        {[
          { id: "overview", label: isAr ? "الملخص التنفيذي والأداء المالي" : "Executive & Financials", icon: TrendingUp },
          { id: "products", label: isAr ? "تحليل المبيعات والمنتجات" : "Products Performance", icon: Package },
          { id: "channels", label: isAr ? "أداء القنوات والمحادثات" : "Channels & Conversations", icon: MessageCircle },
          { id: "customers", label: isAr ? "سلوك العملاء والاحتفاظ" : "Customer Retention & LTV", icon: Users },
          { id: "shifts", label: isAr ? "الكاشير والورديات والتشغيل" : "POS & Shift Operations", icon: Clock },
        ].map((tab) => {
          const Icon = tab.icon;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                "flex items-center gap-2 px-3.5 py-2 rounded-xl transition-all",
                activeTab === tab.id
                  ? "bg-primary text-primary-foreground font-semibold shadow-xs"
                  : "bg-surface hover:bg-surface/80 text-muted-foreground hover:text-foreground border border-border/70"
              )}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* ========================================================= */}
      {/* TAB 1: EXECUTIVE & FINANCIAL OVERVIEW                     */}
      {/* ========================================================= */}
      {activeTab === "overview" && (
        <div className="space-y-6">
          {/* Top Metric Strip */}
          {statsError ? (
            <div role="alert" className="rounded-2xl border border-border bg-card p-4 flex flex-wrap items-center gap-3 text-[13px] text-muted-foreground">
              <span>{statsError}</span>
              <button type="button" onClick={retryStats} className="text-primary underline">
                {t("common.retry", "Retry")}
              </button>
            </div>
          ) : null}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="rounded-2xl border border-border bg-card p-4 shadow-2xs space-y-2">
              <div className="flex items-center justify-between text-muted-foreground">
                <span className="text-[12px]">{isAr ? "صافي المبيعات" : "Net Sales"}</span>
                <span className="h-8 w-8 rounded-lg bg-primary/10 text-primary grid place-items-center">
                  <ShoppingBag className="h-4 w-4" />
                </span>
              </div>
              <div className="font-display text-[22px] font-bold text-foreground tabular-nums">
                {numbersReady ? formatCurrency(netSales) : "—"}
              </div>
              <div className="text-[11.5px] text-emerald-600 dark:text-emerald-400 flex items-center gap-1 font-medium">
                {numbersReady ? (
                  <>
                    <TrendingUp className="h-3.5 w-3.5" />
                    <span>{isAr ? "أداء مستقر في آخر 30 يوماً" : "Stable last 30 days"}</span>
                  </>
                ) : (
                  "—"
                )}
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-2xs space-y-2">
              <div className="flex items-center justify-between text-muted-foreground">
                <span className="text-[12px]">{isAr ? "إجمالي الطلبات" : "Total Orders"}</span>
                <span className="h-8 w-8 rounded-lg bg-accent/10 text-accent grid place-items-center">
                  <Package className="h-4 w-4" />
                </span>
              </div>
              <div className="font-display text-[22px] font-bold text-foreground tabular-nums">
                {numbersReady ? ordersCount.toLocaleString() : "—"}
              </div>
              <div className="text-[11.5px] text-muted-foreground">
                {isAr ? "من الكاشير والقنوات" : "From POS & channels"}
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-2xs space-y-2">
              <div className="flex items-center justify-between text-muted-foreground">
                <span className="text-[12px]">{isAr ? "متوسط الفاتورة" : "Avg Order Value"}</span>
                <span className="h-8 w-8 rounded-lg bg-blue-500/10 text-blue-600 grid place-items-center">
                  <CreditCard className="h-4 w-4" />
                </span>
              </div>
              <div className="font-display text-[22px] font-bold text-foreground tabular-nums">
                {numbersReady ? formatCurrency(aov) : "—"}
              </div>
              <div className="text-[11.5px] text-muted-foreground">
                {isAr ? "لكل عملية بيع ناجحة" : "Per completed sale"}
              </div>
            </div>

            <div className="rounded-2xl border border-border bg-card p-4 shadow-2xs space-y-2">
              <div className="flex items-center justify-between text-muted-foreground">
                <span className="text-[12px]">{isAr ? "نسبة المرتجعات (آخر 30 يوماً)" : "Return rate (last 30 days)"}</span>
                <span className="h-8 w-8 rounded-lg bg-emerald-500/10 text-emerald-600 grid place-items-center">
                  <Percent className="h-4 w-4" />
                </span>
              </div>
              <div className="font-display text-[22px] font-bold text-foreground tabular-nums">
                {numbersReady && refundRate !== null ? `${refundRate}%` : "—"}
              </div>
              <div className="text-[11.5px] text-emerald-600 dark:text-emerald-400 font-medium">
                {!live || live.overviewLoading
                  ? (isAr ? "جارٍ التحميل…" : "Loading…")
                  : live.overviewError
                    ? (
                      <span>
                        {isAr ? "تعذّر تحميل نسبة المرتجعات" : "Could not load the return rate"}{" "}
                        <button type="button" onClick={live.retryOverview} className="text-primary underline">
                          {t("common.retry", "Retry")}
                        </button>
                      </span>
                    )
                    : refundRate === null
                      ? (isAr ? "لا توجد مبيعات بعد لحساب نسبة المرتجعات" : "No sales yet to measure a return rate")
                      : (isAr
                        ? `نسبة المرتجعات: ${refundRate}% — قيمة المرتجعات ÷ إجمالي مبيعات آخر 30 يومًا (رقم محسوب من مبيعاتك، مش تقدير)`
                        : `Return rate: ${refundRate}% — refunds ÷ gross sales, last 30 days (measured from your sales, not an estimate)`)}
              </div>
            </div>
          </div>

          {/* Plain Business Explanation Card */}
          <div className="rounded-2xl border border-border bg-gradient-to-r from-primary/5 via-card to-card p-5 space-y-3">
            <div className="flex items-center gap-2 text-primary font-bold text-[14.5px]">
              <Sparkles className="h-4 w-4" />
              <span>{isAr ? "ماذا تعني هذه الأرقام لمتجرك؟" : "What do these numbers mean for your store?"}</span>
            </div>
            <p className="text-[13.5px] text-foreground leading-relaxed">
              {ordersCount === 0
                ? (isAr
                  ? "لسه مفيش مبيعات مسجّلة في الفترة دي، فمفيش أرقام نقرأها بعد. أول ما تبيع من الكاشير أو توصلك طلبات من القنوات، هتظهر مبيعاتك وطلباتك ونسبة مرتجعاتك هنا من بيانات محلك نفسه."
                  : "No sales are recorded in this period yet, so there is nothing to read. Once you sell at the till or take channel orders, your sales, orders and return rate will appear here from your own shop's data.")
                : refundRate !== null && refundRate > 5
                  ? (isAr
                    ? `نسبة المرتجعات ${refundRate}% من إجمالي مبيعات آخر 30 يوماً — راجع أسباب الإرجاع في سجل المرتجعات قبل ما تزود بضاعة.`
                    : `Returns are ${refundRate}% of gross sales in the last 30 days — check the return reasons before ordering more stock.`)
                  : (isAr
                    ? "الأرقام اللي فوق من مبيعات محلك المسجّلة نفسها. قارنها بفترة قبلها من تقارير الكاشير عشان تعرف الاتجاه، مش من يوم واحد."
                    : "The numbers above come from your shop's own recorded sales. Compare them with an earlier period in the till reports to see the direction, not from a single day.")}
            </p>
          </div>

          {/* SINGLE UNIFIED MASTER CHART */}
          <SectionCard
            title={isAr ? "الرسم البياني الموحد الشامل للأداء" : "Unified Master Performance Chart"}
            description={isAr ? "رسم بياني واحد متكامل يجمع حركة مبيعاتك وطلباتك ومتوسط الفاتورة مع إمكانية التبديل الفوري." : "One interactive chart unifying sales, order volume, and basket size."}
            bodyClassName="pt-2"
          >
            {/* Chart Metric Switcher Buttons */}
            <div className="flex flex-wrap items-center gap-2 mb-4">
              <span className="text-[12px] text-muted-foreground me-1 font-medium">
                {isAr ? "عرض حسب:" : "View Metric:"}
              </span>
              {[
                { id: "revenue", label: isAr ? "إجمالي المبيعات" : "Net Revenue" },
                { id: "orders", label: isAr ? "عدد الطلبات" : "Orders Count" },
                { id: "aov", label: isAr ? "متوسط الفاتورة" : "Avg Order Value" },
              ].map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setChartMetric(m.id)}
                  className={cn(
                    "px-3 py-1.5 rounded-lg text-[12px] font-semibold transition-colors",
                    chartMetric === m.id
                      ? "bg-primary text-primary-foreground shadow-xs"
                      : "bg-surface hover:bg-surface/80 text-muted-foreground border border-border/80"
                  )}
                >
                  {m.label}
                </button>
              ))}
            </div>

            {/* The Unified Chart */}
            <div className="h-[300px] w-full">
              {!numbersReady && !statsError ? (
                <div className="grid h-full place-items-center text-[13px] text-muted-foreground">
                  {t("common.loading", "Loading…")}
                </div>
              ) : statsError ? (
                <div role="alert" className="grid min-h-16 place-items-center gap-2 px-4 text-center text-[13px] text-muted-foreground">
                  <span>{statsError}</span>
                  <button type="button" onClick={retryStats} className="text-primary underline">
                    {t("common.retry", "Retry")}
                  </button>
                </div>
              ) : masterChartData.length === 0 ? (
                <div role="status" className="grid min-h-16 place-items-center text-[13px] text-muted-foreground">
                  {isAr ? "لا توجد حركات مبيعات في هذه الفترة." : t("analytics.noData")}
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={masterChartData} margin={{ top: 10, right: 10, left: 10, bottom: 0 }}>
                    <defs>
                      <linearGradient id="masterGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="hsl(var(--primary))" stopOpacity={0.35} />
                        <stop offset="100%" stopColor="hsl(var(--primary))" stopOpacity={0.0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="label" tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }} axisLine={false} tickLine={false} minTickGap={24} />
                    <YAxis
                      tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
                      axisLine={false}
                      tickLine={false}
                      width={52}
                      tickFormatter={(v) => chartMetric === "orders" ? v : `${(v / 1000).toFixed(0)}k`}
                    />
                    <Tooltip content={<UnifiedChartTooltip metric={chartMetric} />} cursor={{ stroke: "hsl(var(--border))" }} />
                    <Area
                      type="monotone"
                      dataKey="value"
                      name={chartMetric === "orders" ? (isAr ? "الطلبات" : "Orders") : (isAr ? "المبلغ" : "Amount")}
                      stroke="hsl(var(--primary))"
                      strokeWidth={2.5}
                      fill="url(#masterGrad)"
                      dot={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </div>
          </SectionCard>

          {/* Actionable Next Steps */}
          <SectionCard title={isAr ? "أهم الإجراءات والفرص المقترحة لمتجرك" : "Recommended Opportunities"} bodyClassName="pt-2">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div className="p-3.5 rounded-xl border border-border bg-surface/50 space-y-1.5">
                <div
                  className={cn(
                    "flex items-center gap-2 font-semibold text-[13px]",
                    stockKnown && stockBands.length === 0 ? "text-emerald-500" : "text-amber-500",
                  )}
                >
                  {stockKnown && stockBands.length === 0 ? (
                    <CheckCircle2 className="h-4 w-4" />
                  ) : (
                    <AlertTriangle className="h-4 w-4" />
                  )}
                  <span>{isAr ? "نواقص المخزون" : "Low Stock Alert"}</span>
                </div>
                {!stockKnown ? (
                  statsError ? (
                    <p className="text-[12px] text-muted-foreground">
                      {statsError}{" "}
                      <button type="button" onClick={retryStats} className="text-primary underline">
                        {t("common.retry", "Retry")}
                      </button>
                    </p>
                  ) : (
                    <p className="text-[12px] text-muted-foreground">
                      {isAr ? "جارٍ تحميل حالة المخزون…" : "Loading stock status…"}
                    </p>
                  )
                ) : stockBands.length === 0 ? (
                  <p className="text-[12px] text-muted-foreground">
                    {isAr
                      ? "لا توجد أصناف منخفضة أو نافدة — مخزونك بخير."
                      : "No low or out-of-stock items — your stock is healthy."}
                  </p>
                ) : (
                  <p className="text-[12px] text-muted-foreground">
                    {stockBands.join(" • ")}
                    {" — "}
                    {isAr
                      ? "قم بإنشاء أمر شراء جديد من شاشة المشتريات."
                      : "Create a new purchase order from the purchases screen."}
                  </p>
                )}
                <Link to="/cashier/inventory" className="text-[12px] text-primary font-medium hover:underline inline-block pt-1">
                  {isAr ? "مراجعة المخزون والجرد ←" : "Review Stock →"}
                </Link>
              </div>

              <div className="p-3.5 rounded-xl border border-border bg-surface/50 space-y-1.5">
                <div className="flex items-center gap-2 text-primary font-semibold text-[13px]">
                  <MessageCircle className="h-4 w-4" />
                  <span>{isAr ? "متابعة رسائل الواتساب" : "WhatsApp Follow-ups"}</span>
                </div>
                <p className="text-[12px] text-muted-foreground">
                  {isAr ? "راجع الرسائل اللي مستنية رد، خصوصاً أسئلة السعر والمقاس — العميل اللي مستني غالباً بيروح لغيرك." : "Check messages waiting for a reply, especially price and size questions."}
                </p>
                <Link to="/inbox" className="text-[12px] text-primary font-medium hover:underline inline-block pt-1">
                  {isAr ? "فتح الرسائل ←" : "Open messages →"}
                </Link>
              </div>

              <div className="p-3.5 rounded-xl border border-border bg-surface/50 space-y-1.5">
                <div className="flex items-center gap-2 text-emerald-500 font-semibold text-[13px]">
                  <Award className="h-4 w-4" />
                  <span>{isAr ? "عملاءك اللي بيشتروا كتير" : "Your frequent customers"}</span>
                </div>
                <p className="text-[12px] text-muted-foreground">
                  {isAr ? "شوف قائمة عملاءك وطلبات كل واحد، وكلّم اللي بقاله فترة ما اشتراش." : "See your customers and each one's orders, and message anyone who has not bought in a while."}
                </p>
                <Link to="/customers" className="text-[12px] text-primary font-medium hover:underline inline-block pt-1">
                  {isAr ? "فتح العملاء ←" : "Open customers →"}
                </Link>
              </div>
            </div>
          </SectionCard>
        </div>
      )}

      {activeTab === "products" && (
        <SectionCard
          title={isAr ? "أفضل المنتجات مبيعاً" : "Best-selling products"}
          description={isAr ? "من مبيعات محلك المسجّلة، مش أرقام جاهزة." : "From your shop's recorded sales, never sample numbers."}
        >
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            {isAr
              ? "ترتيب المنتجات حسب المبيعات والربح موجود في تقارير الكاشير، لأنه بيتحسب من فواتيرك وتكلفة كل صنف. افتح التقرير عشان تشوف منتجاتك أنت — الصفحة دي مش هتعرض منتجات أو هوامش من عندها."
              : "Product ranking by sales and profit lives in the till reports, computed from your invoices and each item's cost. Open that report to see your own products — this page will not show invented products or margins."}
          </p>
          <Link to="/cashier/reports" className="mt-3 inline-block text-[13px] font-semibold text-primary hover:underline">
            {isAr ? "فتح تقارير الكاشير ←" : "Open till reports →"}
          </Link>
        </SectionCard>
      )}

      {/* ========================================================= */}
      {/* TAB 3: CHANNELS & CONVERSATION ANALYTICS                   */}
      {/* ========================================================= */}
      {activeTab === "channels" && (
        <div className="space-y-6">
          <SectionCard
            title={isAr ? "مقارنة المبيعات والتحويل عبر القنوات" : "Channels & Conversion Overview"}
            description={isAr ? "مقارنة دقيقة بين الواتساب والإنستجرام والماسنجر والتليجرام مقابل الكاشير المباشر." : "Performance comparison across omnichannel touchpoints."}
          >
            <div className="overflow-x-auto">
              <table className="w-full text-start">
                <thead>
                  <tr className="border-b border-border text-[11.5px] uppercase tracking-wider text-muted-foreground">
                    <th className="font-semibold py-3 text-start">{isAr ? "القناة" : "Channel"}</th>
                    <th className="font-semibold py-3 text-center">{isAr ? "عدد الطلبات" : "Conversions"}</th>
                    <th className="font-semibold py-3 text-right">{isAr ? "إجمالي الإيراد" : "Revenue"}</th>
                    <th className="font-semibold py-3 text-right">{isAr ? "نسبة المساهمة" : "Share"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {!numbersReady ? (
                    // Skeleton rows mirroring the table while the numbers load,
                    // instead of the fabricated zero sources.
                    [0, 1, 2, 3].map((i) => (
                      <tr key={i} className="animate-pulse" aria-hidden="true">
                        <td className="py-3.5"><div className="h-3 w-24 rounded bg-surface" /></td>
                        <td className="py-3.5"><div className="mx-auto h-3 w-10 rounded bg-surface" /></td>
                        <td className="py-3.5"><div className="ms-auto h-3 w-16 rounded bg-surface" /></td>
                        <td className="py-3.5"><div className="ms-auto h-3 w-8 rounded bg-surface" /></td>
                      </tr>
                    ))
                  ) : statsError ? (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-[13px] text-muted-foreground">
                        <div role="alert" className="flex flex-wrap items-center justify-center gap-3">
                          <span>{statsError}</span>
                          <button type="button" onClick={retryStats} className="text-primary underline">
                            {t("common.retry", "Retry")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ) : !sources || sources.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-6 text-center text-[13px] leading-relaxed text-muted-foreground">
                        {isAr
                          ? "لسه مفيش تقسيم مبيعات حسب القناة لمحلك. أول ما تتسجّل مبيعات من الكاشير والقنوات المربوطة، هيظهر هنا كل قناة جابت كام — من بياناتك، مش تقدير."
                          : "No per-channel sales split for your shop yet. Once till and connected-channel sales are recorded, each channel's share will appear here from your own data."}
                      </td>
                    </tr>
                  ) : (
                    sources.map((s, idx) => {
                    const rev = Number(s.revenue || 0);
                    const share = netSales > 0 ? Math.round((rev / netSales) * 100) : 0;
                    return (
                      <tr key={idx} className="hover:bg-surface/50 transition-colors">
                        <td className="py-3.5 text-start font-semibold text-[13.5px] flex items-center gap-2">
                          <span className="h-2.5 w-2.5 rounded-full bg-primary" />
                          <span>{s.source}</span>
                        </td>
                        <td className="py-3.5 text-center text-[13px] tabular-nums font-semibold">
                          {s.conversions} {isAr ? "طلب" : "orders"}
                        </td>
                        <td className="py-3.5 text-right font-display text-[14px] font-bold tabular-nums text-foreground">
                          {formatCurrency(rev)}
                        </td>
                        <td className="py-3.5 text-right font-semibold text-[12.5px] text-primary tabular-nums">
                          {share}%
                        </td>
                      </tr>
                    );
                  })
                  )}
                </tbody>
              </table>
            </div>
          </SectionCard>
        </div>
      )}

      {activeTab === "customers" && (
        <SectionCard
          title={isAr ? "العملاء" : "Customers"}
          description={isAr ? "من طلبات عملائك المسجّلة." : "From your customers' recorded orders."}
        >
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            {isAr
              ? "معدل رجوع العميل وقيمته على المدى الطويل لسه مش بيتحسبوا هنا، فمش هنعرض نسبة جاهزة. اللي تقدر تشوفه دلوقتي هو عملاءك وطلبات كل واحد منهم في صفحة العملاء."
              : "Repeat rate and lifetime value are not computed here yet, so no ready-made percentage is shown. What you can see now is your customers and each one's orders."}
          </p>
          <Link to="/customers" className="mt-3 inline-block text-[13px] font-semibold text-primary hover:underline">
            {isAr ? "فتح العملاء ←" : "Open customers →"}
          </Link>
        </SectionCard>
      )}

      {activeTab === "shifts" && (
        <SectionCard
          title={isAr ? "الكاشير والورديات" : "Till & shifts"}
          description={isAr ? "من ورديات محلك المسجّلة." : "From your shop's recorded shifts."}
        >
          <p className="text-[13px] leading-relaxed text-muted-foreground">
            {isAr
              ? "ساعات الذروة وتوزيع طرق الدفع لسه مش بيتحسبوا هنا، فمش هنعرض نسب جاهزة. وردياتك ومبيعات كل وردية موجودة في شاشة الورديات وتقارير الكاشير."
              : "Peak hours and payment-method split are not computed here yet, so no ready-made percentages are shown. Your shifts and each shift's sales are in the shifts screen and till reports."}
          </p>
          <div className="mt-3 flex flex-wrap gap-4">
            <Link to="/cashier/shifts" className="text-[13px] font-semibold text-primary hover:underline">
              {isAr ? "فتح الورديات ←" : "Open shifts →"}
            </Link>
            <Link to="/cashier/reports" className="text-[13px] font-semibold text-primary hover:underline">
              {isAr ? "فتح تقارير الكاشير ←" : "Open till reports →"}
            </Link>
          </div>
        </SectionCard>
      )}
    </div>
  );
}
