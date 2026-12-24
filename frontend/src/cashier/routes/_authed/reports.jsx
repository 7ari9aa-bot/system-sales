import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/cashier/components/ui/tabs";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ReportsFilters from "@/cashier/components/reports/ReportsFilters";
import SalesReportSection from "@/cashier/components/reports/SalesReportSection";
import ZReportSection from "@/cashier/components/reports/ZReportSection";
import { PERIODS } from "@/cashier/lib/uiConstants";
import { useAuth } from "@/lib/AuthContext";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { useShifts } from "@/cashier/api/useShifts";
import { useSalesReport, useTopProducts } from "@/cashier/api/usePosSale";
import ProductsReportSection from "@/cashier/components/reports/ProductsReportSection";
import { useStock, useStockMaterials, useStockSeasons } from "@/cashier/api/useStock";
import { valuationByCategory } from "@/cashier/api/inventoryValuation";
import InventoryReportSection from "@/cashier/components/reports/InventoryReportSection";
import ProfitReportSection from "@/cashier/components/reports/ProfitReportSection";
import ProfitFilters from "@/cashier/components/reports/ProfitFilters";
import SellThroughSection from "@/cashier/components/reports/SellThroughSection";
import DeadStockSection from "@/cashier/components/reports/DeadStockSection";
import StockAgeSection from "@/cashier/components/reports/StockAgeSection";
import ReorderSection from "@/cashier/components/reports/ReorderSection";
import CashierCustodySection from "@/cashier/components/reports/CashierCustodySection";
import ProfitRollupsSection from "@/cashier/components/reports/ProfitRollupsSection";
import { useSellThrough } from "@/cashier/api/useSellThrough";
import { useDeadStock } from "@/cashier/api/useDeadStock";
import { errorKind } from "@/cashier/components/reports/profitView";
import { sellThroughErrorNotice } from "@/cashier/components/reports/sellThroughView";
import { deadStockErrorNotice } from "@/cashier/components/reports/deadStockView";
import { useProfitReport, useProfitRollups } from "@/cashier/api/useProfitReport";
import { useStockAge } from "@/cashier/api/useStockAge";
import { useReorder } from "@/cashier/api/useReorder";
import { useCashierCustody } from "@/cashier/api/useCashierCustody";
import { useTenantUsers } from "@/cashier/api/useTenantUsers";
import { employeeMap } from "@/cashier/api/shiftAdapter";
import { stockAgeErrorNotice } from "@/cashier/components/reports/stockAgeView";
import { reorderErrorNotice } from "@/cashier/components/reports/reorderView";
import { profitErrorNotice } from "@/cashier/components/reports/profitView";
import { useBrands } from "@/cashier/api/useCatalogWrite";
import { summarizeSales } from "@/cashier/api/salesReport";
import { arabicDay, inRange, previousRange, rangeLabel, resolveRange, shopToday } from "@/cashier/lib/period";
import OverviewSection from "@/cashier/components/reports/OverviewSection";
import { usePayablesAging, useProfitSummary } from "@/cashier/api/useReportOverview";
import { exactMoney, statementRows } from "@/cashier/api/reportOverview";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";

// Only reports that read the backend are listed. The rest (returns by reason, purchases, expenses)
// return when they are built on real data: a made-up figure next to a real Z report would be read
// as the shop's real numbers. Profit is listed because GET /reports/profit/by-variant computes it
// from the real purchase layers, and it says out loud when a cost is missing.
const REPORTS = [
  "overview", "sales", "products", "inventory", "profit", "sellthrough",
  "deadstock", "stockage", "reorder", "custody", "zreport",
].map((key) => ({ key }));

const TAB_TRIGGER =
  "rounded-md px-3 py-1.5 text-[12px] font-normal text-muted-foreground transition-colors hover:bg-primary-soft hover:text-foreground data-[state=active]:bg-[#33322E] data-[state=active]:text-[#F7F5F0] data-[state=active]:shadow-none";

function ErrorRetry({ message, onRetry, retryLabel }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-center gap-3 p-4 text-center">
      <p className="text-sm font-semibold text-rose-600">{message}</p>
      <button type="button" onClick={onRetry}
        className="rounded-md border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-1.5 text-[12px] font-semibold text-foreground hover:bg-muted">
        {retryLabel}
      </button>
    </div>
  );
}

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/62d4eef78_generated_image.png";
const HERO_ALT = "تقارير المحل";

export default function ReportsPage() {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const L = (key, ar, vars) => localize(t, `cashier.reports.${key}`, ar, vars);
  const tabLabel = (key) => {
    switch (key) {
      case "overview": return L("tab.overview", "ملخص الفترة");
      case "sales": return L("tab.sales", "المبيعات");
      case "products": return L("tab.products", "الأصناف");
      case "inventory": return L("tab.inventory", "تقييم المخزون");
      case "profit": return L("tab.profit", "الربح");
      case "sellthrough": return L("tab.sellthrough", "نسبة البيع");
      case "deadstock": return L("tab.deadstock", "المخزون الراكد");
      case "stockage": return L("tab.stockage", "عمر المخزون");
      case "reorder": return L("tab.reorder", "إعادة الطلب");
      case "custody": return L("tab.custody", "عهدة الكاشير");
      default: return L("tab.zreport", "إغلاق اليوم (Z)");
    }
  };
  // Tab + period live in the URL: refresh, Back and a shared link keep place.
  const [params, setParams] = useSearchParams();
  const tab = REPORTS.some((r) => r.key === params.get("tab")) ? params.get("tab") : "overview";
  const period = [...PERIODS.map((p) => p.key), "custom"].includes(params.get("period"))
    ? params.get("period") : "7d";
  const custom = { from: params.get("from") ?? "", to: params.get("to") ?? "" };
  const compare = params.get("compare") !== "0";
  const range = resolveRange(period, custom);
  const prevRange = previousRange(range);
  const setTab = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev); p.set("tab", next); return p;
  }, { replace: true });
  const setPeriod = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev); p.set("period", next);
    if (next === "custom" && !p.get("from")) {
      p.set("from", range.since); p.set("to", range.until);
    }
    return p;
  }, { replace: true });
  const setCustom = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev);
    p.set("period", "custom"); p.set("from", next.from); p.set("to", next.to);
    return p;
  }, { replace: true });
  const setCompare = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev); p.set("compare", next ? "1" : "0"); return p;
  }, { replace: true });
  // فلتر العلامة والموسم والخامة بتاع تقرير الربح لوحده: الفترة هي فلتر الصفحة المشترك.
  const [profitFilters, setProfitFilters] = useState({ brand: "", season: "", material: "" });

  // Each report loads only while its tab is open (E-22): opening reports no
  // longer fires stock+sales+top+shifts+brands+seasons+materials upfront.
  const stockQuery = useStock({}, tab === "inventory");
  const valuation = valuationByCategory(stockQuery.data ?? []);
  const salesQuery = useSalesReport(period, tab === "sales" || tab === "overview", range);
  const topQuery = useTopProducts(period, tab === "products" || tab === "overview", range);
  const prevSalesQuery = useSalesReport(period, tab === "overview" && compare, prevRange);
  const profitSummaryQuery = useProfitSummary(range, { enabled: tab === "overview" });
  const prevProfitSummaryQuery = useProfitSummary(prevRange, { enabled: tab === "overview" && compare });
  const payablesQuery = usePayablesAging({ enabled: tab === "overview" });
  const daily = salesQuery.data ?? [];

  // التقرير بيتطلب لما تاب الربح يتفتح: كاشير مش من حقه يشوفه، فمش محتاج طلب يترفض بـ403
  // ويسجّل خطأ كل مرة يفتح شاشة التقارير.
  const profitQueryResult = useProfitReport({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "profit",
    range,
  });
  // التصريف بيستخدم نفس فلاتر الربح (علامة وموسم وخامة)، والراكد مالوش فلاتر: مدته من إعدادات المحل.
  const sellThroughResult = useSellThrough({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "sellthrough",
    range,
  });
  const deadStockResult = useDeadStock({ enabled: tab === "deadstock" });
  // عمر المخزون وإعادة الطلب عن الرف دلوقتي، مش عن فترة: بيطلبوا لما تابهم يفتح بس.
  const stockAgeResult = useStockAge({ enabled: tab === "stockage" });
  const reorderResult = useReorder({ enabled: tab === "reorder" });
  // عهدة الكاشير للمدير بس (pos:override): بتتطلب لما تابها يتفتح بس، والـ403 جملة مش إعادة محاولة.
  const custodyResult = useCashierCustody(period, { enabled: tab === "custody", range });
  const custodyMembers = useTenantUsers({ enabled: tab === "custody" });
  // تجميعات الربح بنفس فترة وفلاتر تاب الربح، طلب لوحده عشان جدول الأصناف ما يستناهاش.
  const profitRollupsResult = useProfitRollups({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "profit",
    range,
  });
  const filterListsEnabled = tab === "profit" || tab === "sellthrough";
  const brandsQuery = useBrands(filterListsEnabled);
  const seasonsQuery = useStockSeasons(filterListsEnabled);
  const materialsQuery = useStockMaterials(filterListsEnabled);
  const profitNotice = profitQueryResult.isError ? profitErrorNotice(profitQueryResult.error, t) : null;
  const sellThroughNotice = sellThroughResult.isError
    ? sellThroughErrorNotice(sellThroughResult.error, errorKind(sellThroughResult.error), t)
    : null;
  const deadStockNotice = deadStockResult.isError
    ? deadStockErrorNotice(deadStockResult.error, errorKind(deadStockResult.error), t)
    : null;
  const stockAgeNotice = stockAgeResult.isError
    ? stockAgeErrorNotice(stockAgeResult.error, errorKind(stockAgeResult.error), t)
    : null;
  const reorderNotice = reorderResult.isError
    ? reorderErrorNotice(reorderResult.error, errorKind(reorderResult.error), t)
    : null;

  // ورديات نفس الفترة المختارة من الخادم (تقرير Z يتبع فلتر الفترة مثل باقي التقارير).
  const { user } = useAuth();
  const shifts = useShifts({
    employees: user?.id ? { [user.id]: user.full_name || user.email } : {},
    enabled: tab === "zreport",
  });
  const zRows = (shifts.data ?? []).filter((r) => inRange(r.date, range));

  const periodLabel = period === "custom"
    ? rangeLabel(range, lang)
    : localize(t, `cashier.reports.period.${period}`,
      PERIODS.find((p) => p.key === period)?.label ?? "");
  const rangeText = compare
    ? L("overview.rangeCompare", "{range} • تقارن بـ {prev}", {
        range: rangeLabel(range, lang), prev: rangeLabel(prevRange, lang),
      })
    : rangeLabel(range, lang);
  const totals = summarizeSales(daily);
  const periodApplies = tab !== "inventory" && tab !== "deadstock" && tab !== "stockage" && tab !== "reorder";
  const retryLabel = L("retry", "إعادة المحاولة");
  const loading = (key, ar) => (
    <p className="p-4 text-center text-sm text-muted-foreground" role="status">{L(key, ar)}</p>
  );
  const notice = (n, onRetry) => (
    <div className="space-y-4">
      <p
        className={
          n.tone === "forbidden"
            ? "border p-4 text-[12.5px] border-border bg-card text-center text-muted-foreground"
            : "p-4 text-sm font-semibold text-center text-rose-600"
        }
        role="alert"
      >
        {n.message}
      </p>
      {n.tone !== "forbidden" ? (
        <p className="text-center">
          <button type="button" onClick={onRetry}
            className="rounded-md border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-1.5 text-[12px] font-semibold text-foreground hover:bg-muted">
            {retryLabel}
          </button>
        </p>
      ) : null}
    </div>
  );

  const overviewSales = { ...totals, rows: daily };
  const overviewPrevSales = prevSalesQuery.data
    ? { ...summarizeSales(prevSalesQuery.data), rows: prevSalesQuery.data }
    : null;
  const profitForbidden = profitSummaryQuery.error?.status === 403;
  const overviewEmpty = !salesQuery.isLoading && !salesQuery.isError
    && totals.invoices === 0 && (payablesQuery.data?.total ?? 0) === 0
    && !(topQuery.data?.length);
  const firstDay = overviewEmpty && period !== "custom"
    && (!compare || (overviewPrevSales?.invoices ?? 0) === 0);

  const exportReportCsv = () => {
    if (tab === "sales") {
      exportCsv(`fihrist-sales-${range.since}-${range.until}.csv`, [
        { key: "date", header: L("col.date", "التاريخ") },
        { key: "invoices", header: L("col.invoices", "عدد الفواتير") },
        { key: "pieces", header: L("col.piecesSold", "القطع المباعة") },
        { key: "gross", header: L("col.grossBeforeDiscount", "الإجمالي قبل الخصم"), value: (r) => exactMoney(r.gross) },
        { key: "discount", header: L("col.discounts", "الخصومات"), value: (r) => exactMoney(r.discount) },
        { key: "returns", header: L("col.returns", "المرتجعات"), value: (r) => exactMoney(r.returns) },
        { key: "net", header: L("col.netSales", "صافي المبيعات"), value: (r) => exactMoney(r.net) },
      ], daily);
      return;
    }
    const rows = statementRows({
      sales: overviewSales,
      profit: profitSummaryQuery.data ?? null,
      prevSales: compare ? overviewPrevSales : null,
      prevProfit: compare ? (prevProfitSummaryQuery.data ?? null) : null,
    });
    exportCsv(`fihrist-report-${range.since}-${range.until}.csv`, [
      { key: "item", header: L("overview.colItem", "البند"), value: (r) => L(`overview.csv.${r.key}`, r.key) },
      { key: "value", header: rangeLabel(range, lang), value: (r) => exactMoney(r.value) },
      ...(compare ? [{ key: "prev", header: rangeLabel(prevRange, lang), value: (r) => (r.prev === null ? "" : exactMoney(r.prev)) }] : []),
    ], rows);
  };

  return (
    <LedgerPage
      className="bg-white"
      hero={
        <PageHero
          compact
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title={L("pageTitle", "تقارير المحل")}
          description={L("pageDesc", "مبيعات وربح ومخزون المحل من الفواتير ودفاتر المخزون الفعلية")}
        >
          <span className="flex gap-2 print:hidden">
            <button type="button" onClick={() => window.print()}
              className="h-9 rounded-lg border border-white/50 bg-white/10 px-3.5 text-sm font-semibold text-white hover:bg-white/20">
              {L("overview.print", "طباعة التقرير")}
            </button>
            {(tab === "overview" || tab === "sales") ? (
              <button type="button" onClick={exportReportCsv}
                className="h-9 rounded-lg bg-white px-3.5 text-sm font-semibold text-[#17242b] hover:bg-[#e7f2f0]">
                {L("overview.exportCsv", "تصدير CSV")}
              </button>
            ) : null}
          </span>
        </PageHero>
      }
    >
      <div className="print:hidden">
        {periodApplies ? (
          <ReportsFilters
            period={period}
            onPeriod={setPeriod}
            custom={custom}
            onCustom={setCustom}
            compare={tab === "overview" ? compare : null}
            onCompare={tab === "overview" ? setCompare : null}
            rangeText={rangeText}
            onReset={() => {
              setPeriod("7d");
              if (tab === "profit" || tab === "sellthrough") {
                setProfitFilters({ brand: "", season: "", material: "" });
              }
            }}
            extraActiveCount={
              tab === "profit" || tab === "sellthrough"
                ? [profitFilters.brand, profitFilters.season, profitFilters.material].filter(Boolean).length
                : 0
            }
          >
            {tab === "profit" || tab === "sellthrough" ? (
              <ProfitFilters
                values={profitFilters}
                onChange={setProfitFilters}
                brands={brandsQuery.data ?? []}
                seasons={seasonsQuery.data ?? []}
                materials={materialsQuery.data ?? []}
                t={t}
              />
            ) : null}
          </ReportsFilters>
        ) : (
          // No disabled period box pretending to filter a shelf-as-of-now report: the
          // sentence says why there is no period here, and the period stays in the URL
          // for the tabs it does apply to.
          <p className="mb-4 text-[11.5px] text-muted-foreground" role="note">
            {L("periodNotApplied", "هذا التقرير عن الوضع الحالي، فلا يتبع فلتر الفترة.")}
          </p>
        )}
      </div>

      <Tabs value={tab} onValueChange={setTab} dir={lang === "ar" ? "rtl" : "ltr"} className="flex min-h-0 flex-1 flex-col">
        <TabsList className="flex h-auto w-full shrink-0 flex-wrap justify-start gap-1 rounded-none border border-border border-b-0 rounded-2xl border border-border bg-card shadow-card p-1.5 print:hidden">
          {REPORTS.map((report) => (
            <TabsTrigger key={report.key} value={report.key} className={TAB_TRIGGER}>
              {tabLabel(report.key)}
            </TabsTrigger>
          ))}
          {/* سجل العمليات يعيش تحت التقارير (مش في السايدبار الرئيسي) */}
          <Link
            to="/cashier/activity-log"
            className="rounded-md px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:bg-primary-soft"
          >
            {localize(t, "cashier.activity.pageTitle", "سجل العمليات")}
          </Link>
        </TabsList>

        <TabsContent value="overview" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          <div className="print-area flex min-h-0 flex-1 flex-col gap-3 bg-white">
            <div className="hidden print:block">
              <h1 className="text-xl font-bold">{L("pageTitle", "تقارير المحل")} — {L("tab.overview", "ملخص الفترة")}</h1>
              <p className="text-sm">{rangeText}</p>
              <p className="text-sm">{L("overview.generatedOn", "أُنشئ {date}", { date: arabicDay(shopToday(), lang) })}</p>
            </div>
            {salesQuery.isLoading ? loading("loadingSales", "جارٍ تحميل المبيعات…")
              : salesQuery.isError ? (
                <ErrorRetry message={L("salesFailed", "تعذّر تحميل تقرير المبيعات. حاول مرة أخرى.")}
                  onRetry={() => salesQuery.refetch()} retryLabel={retryLabel} />
              ) : firstDay ? (
                <div className="flex min-h-0 flex-1 flex-col gap-4 rounded-xl border border-[#e3e8ea] bg-white p-4">
                  <div className="flex shrink-0 flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h2 className="text-base font-semibold">{L("overview.firstTitle", "لسه ما فيش تقرير يتعرض")}</h2>
                      <p className="mt-1 max-w-xl text-sm leading-6 text-[#5b6d74]">
                        {L("overview.firstBody", "التقرير بيتبني من فواتيرك ومشترياتك ومصروفاتك الفعلية. أول ما تبيع وتسجل تكلفة، هتلاقي هنا صافي المبيعات والربح والمستحقات.")}
                      </p>
                    </div>
                    <span className="num rounded-full border border-[#e3e8ea] px-3 py-1 text-xs font-semibold text-[#5b6d74]">{rangeText}</span>
                  </div>
                  {/* The three real inputs the report is built from, each a working
                      link, distributed over the full remaining height. */}
                  <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-3">
                    {[
                      { to: "/cashier/purchases", dest: localize(t, "pur.title", "المشتريات"), title: L("overview.firstStep1", "1 — سجل مشترياتك"), body: L("overview.firstStep1Body", "فاتورة الشراء هي اللي بتدي كل قطعة تكلفتها، ومنها يتحسب الربح صح.") },
                      { to: "/cashier/pos", dest: localize(t, "nav.pos", "الكاشير"), title: L("overview.firstStep2", "2 — افتح وردية وبِع"), body: L("overview.firstStep2Body", "كل فاتورة من الكاشير تدخل تقرير المبيعات في يومها بتوقيت القاهرة.") },
                      { to: "/cashier/expenses", dest: localize(t, "nav.expenses", "المصروفات"), title: L("overview.firstStep3", "3 — سجل المصروفات"), body: L("overview.firstStep3Body", "الإيجار والمرتبات والنقل تتخصم من الربح الإجمالي ليطلع صافي الربح.") },
                    ].map((step) => (
                      <Link key={step.to} to={step.to}
                        className="flex min-h-0 flex-col justify-between gap-3 rounded-xl border border-[#e3e8ea] bg-white p-4 text-start transition-colors hover:border-[#0d5c52]">
                        <span>
                          <b className="block text-sm">{step.title}</b>
                          <span className="mt-1 block text-xs leading-[18px] text-[#5b6d74]">{step.body}</span>
                        </span>
                        <span className="text-xs font-bold text-[#0d5c52]">{step.dest}</span>
                      </Link>
                    ))}
                  </div>
                  {/* Every other report is one tap away, named by its own tab. */}
                  <nav aria-label={L("pageTitle", "تقارير المحل")} className="flex shrink-0 flex-wrap gap-2">
                    {REPORTS.filter((r) => r.key !== "overview").map((r) => (
                      <button key={r.key} type="button" onClick={() => setTab(r.key)}
                        className="rounded-full border border-[#e3e8ea] bg-white px-3 py-1.5 text-xs font-semibold text-[#17242b] transition-colors hover:border-[#0d5c52] hover:text-[#0d5c52]">
                        {tabLabel(r.key)}
                      </button>
                    ))}
                  </nav>
                </div>
              ) : (
                <OverviewSection
                  sales={overviewSales}
                  prevSales={overviewPrevSales}
                  profit={profitSummaryQuery.data ?? null}
                  prevProfit={prevProfitSummaryQuery.data ?? null}
                  profitForbidden={profitForbidden}
                  payables={payablesQuery.data ?? null}
                  topProducts={topQuery.data ?? []}
                  range={range}
                  prevRange={prevRange}
                  compare={compare}
                />
              )}
          </div>
        </TabsContent>
        <TabsContent value="sales" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {salesQuery.isLoading ? loading("loadingSales", "جارٍ تحميل المبيعات…")
            : salesQuery.isError ? (
              <ErrorRetry message={L("salesFailed", "تعذّر تحميل تقرير المبيعات. حاول مرة أخرى.")}
                onRetry={() => salesQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <>
                <SalesReportSection rows={daily} />
                {/* Sales totals belong to the sales tab, above nothing else,
                    and only once real data loaded — never fake zeros on
                    inventory/Z tabs, while loading (E-21), or under the
                    empty state when there are no days to total. */}
                {daily.length ? (
                <LedgerStats
                  className="print:hidden"
                  stats={[
                    { label: L("stat.netSales", "صافي المبيعات"), value: fmtMoney(totals.net), hint: L("stat.netHint", "{period} • من الفواتير الفعلية", { period: periodLabel }), accent: true },
                    { label: L("stat.invoices", "عدد الفواتير"), value: fmtInt(totals.invoices), hint: L("stat.piecesHint", "{n} قطعة مباعة", { n: fmtInt(totals.pieces) }) },
                    { label: L("col.returns", "المرتجعات"), value: fmtMoney(totals.returns), hint: L("stat.returnsHint", "مطروحة من صافي المبيعات") },
                    { label: L("col.discounts", "الخصومات"), value: fmtMoney(totals.discount), hint: L("stat.discountsHint", "خصومات الفواتير في الفترة") },
                  ]}
                />
                ) : null}
              </>
            )}
        </TabsContent>
        <TabsContent value="products" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {topQuery.isLoading ? loading("loadingProducts", "جارٍ تحميل الأصناف…")
            : topQuery.isError ? (
              <ErrorRetry message={L("productsFailed", "تعذّر تحميل تقرير الأصناف. حاول مرة أخرى.")}
                onRetry={() => topQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <ProductsReportSection rows={topQuery.data ?? []} />
            )}
        </TabsContent>
        <TabsContent value="inventory" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {stockQuery.isLoading ? loading("loadingStock", "جارٍ تحميل المخزون…")
            : stockQuery.isError ? (
              <ErrorRetry message={L("stockFailed", "تعذّر تحميل المخزون. حاول مرة أخرى.")}
                onRetry={() => stockQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <InventoryReportSection rows={valuation} />
            )}
        </TabsContent>
        <TabsContent value="profit" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          <div className="flex min-h-0 flex-1 flex-col">
            {profitQueryResult.isPending ? loading("loadingProfit", "جارٍ تحميل تقرير الربح…")
              : profitNotice ? notice(profitNotice, () => profitQueryResult.refetch())
              : (
                <div className="flex min-h-0 flex-1 flex-col gap-3">
                  <ProfitReportSection
                    rows={profitQueryResult.data?.rows ?? []}
                    totals={profitQueryResult.data?.totals ?? null}
                  />
                  {profitRollupsResult.data ? (
                    <ProfitRollupsSection rollups={profitRollupsResult.data} />
                  ) : null}
                </div>
              )}
          </div>
        </TabsContent>
        <TabsContent value="sellthrough" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          <div className="flex min-h-0 flex-1 flex-col">
            {sellThroughResult.isPending ? loading("loadingSell", "جارٍ تحميل تقرير نسبة البيع…")
              : sellThroughNotice ? notice(sellThroughNotice, () => sellThroughResult.refetch())
              : (
                <SellThroughSection
                  rows={sellThroughResult.data?.rows ?? []}
                  totals={sellThroughResult.data?.totals ?? null}
                />
              )}
          </div>
        </TabsContent>
        <TabsContent value="deadstock" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {deadStockResult.isPending ? loading("loadingDead", "جارٍ تحميل المخزون الراكد…")
            : deadStockNotice ? notice(deadStockNotice, () => deadStockResult.refetch())
            : (
              <DeadStockSection
                days={deadStockResult.data?.days ?? null}
                rows={deadStockResult.data?.rows ?? []}
                totals={deadStockResult.data?.totals ?? null}
              />
            )}
        </TabsContent>
        <TabsContent value="stockage" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {stockAgeResult.isPending ? loading("loadingAge", "جارٍ تحميل عمر المخزون…")
            : stockAgeNotice ? notice(stockAgeNotice, () => stockAgeResult.refetch())
            : (
              <StockAgeSection
                buckets={stockAgeResult.data?.buckets ?? []}
                rows={stockAgeResult.data?.rows ?? []}
                rowsTruncated={stockAgeResult.data?.rowsTruncated ?? 0}
                totals={stockAgeResult.data?.totals ?? null}
              />
            )}
        </TabsContent>
        <TabsContent value="reorder" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {reorderResult.isPending ? loading("loadingReorder", "جارٍ تحميل إعادة الطلب…")
            : reorderNotice ? notice(reorderNotice, () => reorderResult.refetch())
            : (
              <ReorderSection
                windowDays={reorderResult.data?.windowDays ?? null}
                rows={reorderResult.data?.rows ?? []}
                totals={reorderResult.data?.totals ?? null}
              />
            )}
        </TabsContent>
        <TabsContent value="custody" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {custodyResult.isPending ? loading("loadingCustody", "جارٍ تحميل عهدة الكاشير…")
            : custodyResult.isError ? (
              custodyResult.error?.status === 403 ? (
                <p className="border p-4 text-[12.5px] border-border bg-card text-center text-muted-foreground" role="alert">
                  {L("custodyForbidden", "تقرير عهدة الكاشير للمدير وصاحب المحل فقط، لأنه يسمّي من كان عنده عجز.")}
                </p>
              ) : (
                <ErrorRetry message={L("custodyFailed", "تعذّر تحميل تقرير عهدة الكاشير. حاول مرة أخرى.")}
                  onRetry={() => custodyResult.refetch()} retryLabel={retryLabel} />
              )
            ) : (
              <CashierCustodySection
                rows={custodyResult.data ?? []}
                names={employeeMap(custodyMembers.data, user?.id ? { id: user.id, name: user.full_name || user.email } : null)}
              />
            )}
        </TabsContent>
        <TabsContent value="zreport" className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto scroll-slim">
          {shifts.isLoading ? loading("loadingShifts", "جارٍ تحميل الورديات…")
            : shifts.isError ? (
              <ErrorRetry message={L("shiftsFailed", "تعذّر تحميل الورديات. حاول مرة أخرى.")}
                onRetry={() => shifts.refetch()} retryLabel={retryLabel} />
            ) : (
              <ZReportSection rows={zRows} />
            )}
        </TabsContent>
      </Tabs>
    </LedgerPage>
  );
}
