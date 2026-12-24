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
import { inShopPeriod } from "@/cashier/lib/period";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";

// Only reports that read the backend are listed. The rest (returns by reason, purchases, expenses)
// return when they are built on real data: a made-up figure next to a real Z report would be read
// as the shop's real numbers. Profit is listed because GET /reports/profit/by-variant computes it
// from the real purchase layers, and it says out loud when a cost is missing.
const REPORTS = [
  { key: "sales", label: "المبيعات" },
  { key: "products", label: "الأصناف" },
  { key: "inventory", label: "تقييم المخزون" },
  { key: "profit", label: "الربح" },
  { key: "sellthrough", label: "نسبة البيع" },
  { key: "deadstock", label: "المخزون الراكد" },
  { key: "stockage", label: "عمر المخزون" },
  { key: "reorder", label: "إعادة الطلب" },
  { key: "custody", label: "عهدة الكاشير" },
  { key: "zreport", label: "إغلاق اليوم (Z)" },
];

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
  // Tab + period live in the URL: refresh, Back and a shared link keep place.
  const [params, setParams] = useSearchParams();
  const tab = REPORTS.some((r) => r.key === params.get("tab")) ? params.get("tab") : "sales";
  const period = PERIODS.some((p) => p.key === params.get("period")) ? params.get("period") : "7d";
  const setTab = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev); p.set("tab", next); return p;
  }, { replace: true });
  const setPeriod = (next) => setParams((prev) => {
    const p = new URLSearchParams(prev); p.set("period", next); return p;
  }, { replace: true });
  // فلتر العلامة والموسم والخامة بتاع تقرير الربح لوحده: الفترة هي فلتر الصفحة المشترك.
  const [profitFilters, setProfitFilters] = useState({ brand: "", season: "", material: "" });

  // Each report loads only while its tab is open (E-22): opening reports no
  // longer fires stock+sales+top+shifts+brands+seasons+materials upfront.
  const stockQuery = useStock({}, tab === "inventory");
  const valuation = valuationByCategory(stockQuery.data ?? []);
  const salesQuery = useSalesReport(period, tab === "sales");
  const topQuery = useTopProducts(period, tab === "products");
  const daily = salesQuery.data ?? [];

  // التقرير بيتطلب لما تاب الربح يتفتح: كاشير مش من حقه يشوفه، فمش محتاج طلب يترفض بـ403
  // ويسجّل خطأ كل مرة يفتح شاشة التقارير.
  const profitQueryResult = useProfitReport({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "profit",
  });
  // التصريف بيستخدم نفس فلاتر الربح (علامة وموسم وخامة)، والراكد مالوش فلاتر: مدته من إعدادات المحل.
  const sellThroughResult = useSellThrough({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "sellthrough",
  });
  const deadStockResult = useDeadStock({ enabled: tab === "deadstock" });
  // عمر المخزون وإعادة الطلب عن الرف دلوقتي، مش عن فترة: بيطلبوا لما تابهم يفتح بس.
  const stockAgeResult = useStockAge({ enabled: tab === "stockage" });
  const reorderResult = useReorder({ enabled: tab === "reorder" });
  // عهدة الكاشير للمدير بس (pos:override): بتتطلب لما تابها يتفتح بس، والـ403 جملة مش إعادة محاولة.
  const custodyResult = useCashierCustody(period, { enabled: tab === "custody" });
  const custodyMembers = useTenantUsers({ enabled: tab === "custody" });
  // تجميعات الربح بنفس فترة وفلاتر تاب الربح، طلب لوحده عشان جدول الأصناف ما يستناهاش.
  const profitRollupsResult = useProfitRollups({
    period,
    brandId: profitFilters.brand,
    season: profitFilters.season,
    material: profitFilters.material,
    enabled: tab === "profit",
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
  const zRows = (shifts.data ?? []).filter((r) => inShopPeriod(r.date, period));

  const periodLabel = localize(t, `cashier.reports.period.${period}`,
    PERIODS.find((p) => p.key === period)?.label ?? "");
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

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={HERO_ALT}
          title={L("pageTitle", "تقارير المحل")}
          description={L("pageDesc", "مبيعات وربح ومخزون المحل من الفواتير ودفاتر المخزون الفعلية")}
        />
      }
    >
      <div className="print:hidden">
        {periodApplies ? (
          <ReportsFilters
            period={period}
            onPeriod={setPeriod}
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

      <Tabs value={tab} onValueChange={setTab} dir={lang === "ar" ? "rtl" : "ltr"}>
        <TabsList className="flex h-auto w-full flex-wrap justify-start gap-1 rounded-none border border-border border-b-0 rounded-2xl border border-border bg-card shadow-card p-1.5 print:hidden">
          {REPORTS.map((report) => (
            <TabsTrigger key={report.key} value={report.key} className={TAB_TRIGGER}>
              {L(`tab.${report.key}`, report.label)}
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

        <TabsContent value="sales" className="mt-0">
          {salesQuery.isLoading ? loading("loadingSales", "جارٍ تحميل المبيعات…")
            : salesQuery.isError ? (
              <ErrorRetry message={L("salesFailed", "تعذّر تحميل تقرير المبيعات. حاول مرة أخرى.")}
                onRetry={() => salesQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <>
                <SalesReportSection rows={daily} />
                {/* Sales totals belong to the sales tab, above nothing else,
                    and only once real data loaded — never fake zeros on
                    inventory/Z tabs or while loading (E-21). */}
                <LedgerStats
                  className="print:hidden"
                  stats={[
                    { label: L("stat.netSales", "صافي المبيعات"), value: fmtMoney(totals.net), hint: L("stat.netHint", "{period} • من الفواتير الفعلية", { period: periodLabel }), accent: true },
                    { label: L("stat.invoices", "عدد الفواتير"), value: fmtInt(totals.invoices), hint: L("stat.piecesHint", "{n} قطعة مباعة", { n: fmtInt(totals.pieces) }) },
                    { label: L("col.returns", "المرتجعات"), value: fmtMoney(totals.returns), hint: L("stat.returnsHint", "مطروحة من صافي المبيعات") },
                    { label: L("col.discounts", "الخصومات"), value: fmtMoney(totals.discount), hint: L("stat.discountsHint", "خصومات الفواتير في الفترة") },
                  ]}
                />
              </>
            )}
        </TabsContent>
        <TabsContent value="products" className="mt-0">
          {topQuery.isLoading ? loading("loadingProducts", "جارٍ تحميل الأصناف…")
            : topQuery.isError ? (
              <ErrorRetry message={L("productsFailed", "تعذّر تحميل تقرير الأصناف. حاول مرة أخرى.")}
                onRetry={() => topQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <ProductsReportSection rows={topQuery.data ?? []} />
            )}
        </TabsContent>
        <TabsContent value="inventory" className="mt-0">
          {stockQuery.isLoading ? loading("loadingStock", "جارٍ تحميل المخزون…")
            : stockQuery.isError ? (
              <ErrorRetry message={L("stockFailed", "تعذّر تحميل المخزون. حاول مرة أخرى.")}
                onRetry={() => stockQuery.refetch()} retryLabel={retryLabel} />
            ) : (
              <InventoryReportSection rows={valuation} />
            )}
        </TabsContent>
        <TabsContent value="profit" className="mt-0">
          <div>
            {profitQueryResult.isPending ? loading("loadingProfit", "جارٍ تحميل تقرير الربح…")
              : profitNotice ? notice(profitNotice, () => profitQueryResult.refetch())
              : (
                <div className="space-y-4">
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
        <TabsContent value="sellthrough" className="mt-0">
          <div>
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
        <TabsContent value="deadstock" className="mt-0">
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
        <TabsContent value="stockage" className="mt-0">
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
        <TabsContent value="reorder" className="mt-0">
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
        <TabsContent value="custody" className="mt-0">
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
        <TabsContent value="zreport" className="mt-0">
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
