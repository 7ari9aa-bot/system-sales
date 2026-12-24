import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useState } from "react";
import { ClipboardList, Download, LayoutGrid, Percent, Printer, Search, TableProperties, X } from "lucide-react";
import { toast } from "sonner";
import { useOptionalT } from "@/lib/i18n";
import { Button } from "@/cashier/components/ui/button";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import { statusFromSearch } from "@/cashier/components/inventory/stockLink";
import InventoryProductGrid from "@/cashier/components/inventory/InventoryProductGrid";
import InventoryGridSkeleton from "@/cashier/components/inventory/InventoryGridSkeleton";
import SizeMatrixTable from "@/cashier/components/inventory/SizeMatrixTable";
import { inventoryEmptyHint } from "@/cashier/lib/inventoryEmptyHint";
import ProductDetailsDialog from "@/cashier/components/inventory/ProductDetailsDialog";
import VariantMovementsDialog from "@/cashier/components/inventory/VariantMovementsDialog";
import SeasonMarkdownDialog from "@/cashier/components/inventory/SeasonMarkdownDialog";
import { costLabel } from "@/cashier/api/stockAdapter";
import { useStock, useStockCategories, useStockMaterials, useStockSeasons, useStockSummary, useStockWarehouses } from "@/cashier/api/useStock";
import { useBrands } from "@/cashier/api/useCatalogWrite";
import { INVENTORY_STATUS, arabicCount, fmtInt, fmtMoneyShort } from "@/cashier/lib/format";
import { resolveOpenProduct } from "@/cashier/lib/inventoryGroups";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { POS_OVERRIDE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

/**
 * المخزون — model: inventory-page/index.html (2026-12-24).
 * White, fill-screen, compact hero image, one important card (pieces on
 * shelf), tabs, one-line filters, matrix table with internal scroll only.
 * One shared warehouse by default; branch transfers and channel stock
 * allocation were removed by the owner and are NOT re-added here.
 */
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/eb4cf191f_generated_image.png";

const EXPORT_COLUMNS = [
  { header: "المنتج", key: "productName" },
  { header: "كود الصنف (SKU)", key: "sku" },
  { header: "الباركود", key: "barcode" },
  { header: "الموسم", key: "season" },
  { header: "الخامة", key: "material" },
  { header: "اللون", key: "color" },
  { header: "المقاس", key: "size" },
  { header: "الرصيد على الرف", key: "stock" },
  { header: "المتاح للبيع", value: (v) => v.available ?? v.stock },
  { header: "المحجوز", key: "reserved" },
  { header: "وارد في الطريق", key: "incoming" },
  { header: "حد إعادة الطلب", key: "threshold" },
  { header: "متوسط تكلفة الشراء", value: (v) => costLabel(v.buyPrice, (n) => n.toFixed(2)) },
  { header: "حالة التوفر", value: (v) => INVENTORY_STATUS[v.status]?.label ?? "—" },
];

const TABS = [
  { to: "/cashier/inventory", label: "الأرصدة", active: true },
  { to: "/cashier/inventory/movements", label: "سجل الحركة" },
  { to: "/cashier/inventory/stocktake", label: "الجرد" },
  { to: "/cashier/inventory/replenishment", label: "إعادة الطلب" },
  { to: "/cashier/inventory/warehouses", label: "المخازن والفروع" },
  { to: "/cashier/inventory/import", label: "استيراد كميات" },
];

const SEL = "h-9 w-full rounded-lg border border-border bg-white px-2 text-[13px] text-foreground disabled:cursor-not-allowed disabled:opacity-60";
const FIELD_LABEL = "mb-1 block text-[12px] font-semibold text-muted-foreground";

export default function InventoryPage() {
  const t = useOptionalT();
  const { search } = useLocation();
  const [, setSearchParams] = useSearchParams();
  const [filters, setFiltersState] = useState({
    term: new URLSearchParams(search).get("q") ?? "",
    category: "", brand: "", season: "", material: "", size: "", color: "",
    status: statusFromSearch(search),
    warehouse: new URLSearchParams(search).get("warehouse") ?? "",
  });
  const { term, category, brand, season, material, size, color, status, warehouse } = filters;
  const setFilters = (next) => {
    const value = typeof next === "function" ? next(filters) : next;
    setFiltersState(value);
    setSearchParams((prev) => {
      const params = new URLSearchParams(prev);
      if (value.term) params.set("q", value.term); else params.delete("q");
      return params;
    }, { replace: true });
  };
  const set = (key) => (v) => setFilters({ ...filters, [key]: v });
  const [movementsOf, setMovementsOf] = useState(null);
  const [detailsOf, setDetailsOf] = useState(null);
  const [markdownOpen, setMarkdownOpen] = useState(false);
  const [viewMode, setViewMode] = useState(() =>
    typeof window !== "undefined" && window.matchMedia?.("(max-width: 767px)")?.matches ? "grid" : "matrix");

  const stock = useStock({ term, categoryId: category, brandId: brand, season, material, size, color, status, warehouseId: warehouse });
  const summary = useStockSummary(warehouse);
  const categories = useStockCategories();
  const brands = useBrands();
  const seasons = useStockSeasons();
  const materials = useStockMaterials();
  const warehouses = useStockWarehouses();
  const rows = stock.data ?? [];
  const emptyHint = inventoryEmptyHint({ filters, rows });
  const totals = summary.data;
  const access = usePermissions();
  const canMarkdown = mayWrite(access, POS_OVERRIDE);
  const matchedOnly = Boolean(term.trim() || size || color || status);
  const openProduct = resolveOpenProduct(detailsOf, rows, { matchedOnly });
  const warehouseName = (warehouses.data ?? []).find((w) => w.id === warehouse)?.name;
  const activeFilters = [
    term.trim() && { key: "term", label: `بحث: ${term.trim()}` },
    status && { key: "status", label: status === "low" ? "منخفض" : "نافد" },
    warehouse && { key: "warehouse", label: warehouseName ?? "مخزن محدد" },
    category && { key: "category", label: (categories.data ?? []).find((c) => String(c.id) === String(category))?.name ?? "تصنيف محدد" },
    brand && { key: "brand", label: (brands.data ?? []).find((b) => String(b.id) === String(brand))?.name ?? "علامة محددة" },
    season && { key: "season", label: `موسم ${season}` },
    material && { key: "material", label: `خامة ${material}` },
    size && { key: "size", label: `مقاس ${size}` },
    color && { key: "color", label: `لون ${color}` },
  ].filter(Boolean);
  const firstDay = !stock.isPending && !stock.isError && rows.length === 0 && !matchedOnly && !category && !brand && !season && !material;

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col gap-3 bg-white p-4 text-foreground">
      <PageHero compact image={HERO_IMAGE} imageAlt=""
        title={t("inv.title", "المخزون")}
        description={warehouseName ? `أرصدة كل مقاس ولون • ${warehouseName}` : "أرصدة كل مقاس ولون • مخزن واحد مشترك افتراضيًا"}>
        <Button variant="outline" className="h-9 bg-white" onClick={() => {
          exportCsv("المخزون.csv", EXPORT_COLUMNS, rows);
          toast.success(`تم تصدير ${rows.length} سطر مقاس ولون بنجاح`);
        }}><Download className="h-4 w-4" />تصدير ملف CSV</Button>
        <Button variant="outline" className="h-9 bg-white" onClick={() => window.print()}>
          <Printer className="h-4 w-4" />طباعة كشف</Button>
        <Button asChild className="h-9 bg-white font-bold text-foreground hover:bg-white">
          <Link to="/cashier/inventory/stocktake"><ClipboardList className="h-4 w-4" />بدء جرد فعلي</Link>
        </Button>
      </PageHero>

      {/* ملخص: كارت مهم واحد يبرز (قطع على الرف)، الباقي محايد */}
      <section aria-label="ملخص المخزون" className="grid shrink-0 grid-cols-2 gap-3 xl:grid-cols-4">
        <div className="rounded-xl bg-[#0d5c52] p-3 px-4 text-white">
          <p className="text-[12px] text-[#bfe0da]">{t("inv.piecesAll", "قطع على الرف الآن")}</p>
          <p className="num text-[28px] font-bold leading-9">{totals ? fmtInt(totals.pieces) : "…"}</p>
          <p className="text-[12px] text-[#bfe0da]">قيمة بيع متوقعة {totals ? fmtMoneyShort(totals.retailValue) : "…"}</p>
        </div>
        <Kpi label={t("inv.costAll", "قيمة المخزون بسعر الشراء")}
          value={totals ? fmtMoneyShort(totals.costValue) : "…"}
          basis={totals?.unknownCost ? `${arabicCount(totals.unknownCost, { zero: "لا أصناف", one: "صنف واحد", two: "صنفان", few: "أصناف", many: "صنفًا" })} بدون سعر تكلفة` : "كل الأصناف لها سعر تكلفة"} />
        <Kpi label={t("inv.lowAll", "يحتاج إعادة طلب")} value={totals ? fmtInt(totals.alerts) : "…"}
          basis={totals ? `${arabicCount(totals.out, { zero: "لا نفد", one: "نفد صنف", two: "نفد صنفان", few: "نفدت أصناف", many: "صنفًا نفد" })} • ${arabicCount(totals.low, { zero: "لا منخفض", one: "منخفض واحد", two: "منخفضان", few: "منخفضة", many: "منخفضًا" })}` : ""} />
        <Kpi label={t("cashier.branch.incoming", "وارد في الطريق")} value={totals ? fmtInt(totals.incoming) : "…"}
          basis="من مشتريات مفتوحة لم تُستلم بعد" />
      </section>

      <nav aria-label="أقسام المخزون" className="flex shrink-0 gap-1 overflow-x-auto border-b border-border">
        {TABS.map((tab) => (
          <Link key={tab.to} to={tab.to} aria-current={tab.active ? "page" : undefined}
            className={`flex h-9 shrink-0 items-center border-b-2 px-3 text-[14px] font-semibold ${tab.active ? "border-[#0d5c52] text-[#0d5c52]" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
            {tab.label}
          </Link>
        ))}
      </nav>

      {/* فلاتر موزّعة على العرض كله: كل حقل بعنوانه ويأخذ حصته، والبحث
          ضعف حقل عادي — لا فراغ يبتلعه حقل واحد ولا فلاتر مخفية خلف تمرير.
          المقاس واللون كانا في الحالة والطلب بلا حقلين على الشاشة. */}
      <section aria-label="فلاتر المخزون" className="shrink-0 rounded-xl border border-border bg-white px-3 py-2.5">
        <div className="flex flex-wrap items-end gap-x-3 gap-y-2">
          <div className="min-w-[220px] flex-[2_1_260px]">
            <label htmlFor="inv-search" className={FIELD_LABEL}>بحث</label>
            <div className="relative">
              <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <input id="inv-search" value={term} onChange={(e) => set("term")(e.target.value)} type="search"
                aria-label="بحث" placeholder="ابحث بالاسم أو SKU أو الباركود…"
                className="h-9 w-full rounded-lg border border-border bg-white ps-10 pe-3 text-[14px]" />
            </div>
          </div>
          <div>
            <span className={FIELD_LABEL}>حالة الرصيد</span>
            <div className="flex h-9 items-center gap-1" role="group" aria-label="حالة الرصيد">
              {[["", "الكل"], ["low", "منخفض"], ["out", "نافد"]].map(([value, label]) => (
                <button key={value || "all"} type="button" aria-pressed={status === value} onClick={() => set("status")(value)}
                  className={`h-8 shrink-0 rounded-full border px-3 text-[12px] font-semibold ${status === value ? "border-[#0d5c52] bg-[#e7f2f0] text-[#0d5c52]" : "border-border bg-white text-muted-foreground"}`}>
                  {label}
                </button>
              ))}
            </div>
          </div>
          {(warehouses.data ?? []).length > 1 && (
            <FilterSelect label="المخزن" allLabel="كل المخازن" value={warehouse} onChange={set("warehouse")}
              options={(warehouses.data ?? []).map((w) => ({ value: w.id, label: w.name }))} />
          )}
          <FilterSelect label="التصنيف" allLabel="كل التصنيفات" emptyLabel="لا تصنيفات بعد" loading={categories.isPending}
            value={category} onChange={set("category")}
            options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))} />
          <FilterSelect label="العلامة التجارية" allLabel="كل العلامات" emptyLabel="لا علامات تجارية بعد" loading={brands.isPending}
            value={brand} onChange={set("brand")}
            options={(brands.data ?? []).map((b) => ({ value: b.id, label: b.name }))} />
          <FilterSelect label="الموسم" allLabel="كل المواسم" emptyLabel="لا مواسم بعد" loading={seasons.isPending}
            value={season} onChange={set("season")}
            options={(seasons.data ?? []).map((x) => ({ value: x, label: x }))} />
          <FilterSelect label="الخامة" allLabel="كل الخامات" emptyLabel="لا خامات بعد" loading={materials.isPending}
            value={material} onChange={set("material")}
            options={(materials.data ?? []).map((x) => ({ value: x, label: x }))} />
          <div className="min-w-[92px] flex-[1_1_100px]">
            <label htmlFor="inv-size" className={FIELD_LABEL}>المقاس</label>
            <input id="inv-size" value={size} onChange={(e) => set("size")(e.target.value)}
              placeholder="مثلًا M أو 42…" className="h-9 w-full rounded-lg border border-border bg-white px-3 text-[13px]" />
          </div>
          <div className="min-w-[104px] flex-[1_1_120px]">
            <label htmlFor="inv-color" className={FIELD_LABEL}>اللون</label>
            <input id="inv-color" value={color} onChange={(e) => set("color")(e.target.value)}
              placeholder="مثلًا أحمر…" className="h-9 w-full rounded-lg border border-border bg-white px-3 text-[13px]" />
          </div>
          <div>
            <span className={FIELD_LABEL}>العرض</span>
            <div className="flex h-9 shrink-0 items-center gap-1 rounded-lg border border-border bg-white p-1">
              <Button type="button" variant={viewMode === "matrix" ? "default" : "ghost"} size="sm"
                className="h-7 gap-1 text-xs font-semibold" aria-pressed={viewMode === "matrix"} onClick={() => setViewMode("matrix")}>
                <TableProperties className="h-3.5 w-3.5" />مصفوفة</Button>
              <Button type="button" variant={viewMode === "grid" ? "default" : "ghost"} size="sm"
                className="h-7 gap-1 text-xs font-semibold" aria-pressed={viewMode === "grid"} onClick={() => setViewMode("grid")}>
                <LayoutGrid className="h-3.5 w-3.5" />بطاقات</Button>
            </div>
          </div>
        </div>
        {activeFilters.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-border pt-2">
            <span className="text-[12px] font-semibold text-muted-foreground">تصفية مفعّلة:</span>
            {activeFilters.map((f) => (
              <button key={f.key} type="button" onClick={() => set(f.key)("")}
                aria-label={`إلغاء تصفية ${f.label}`}
                className="inline-flex h-7 items-center gap-1 rounded-full border border-[#0d5c52]/40 bg-[#e7f2f0] px-2.5 text-[12px] font-semibold text-[#0d5c52]">
                {f.label}<X className="h-3 w-3" />
              </button>
            ))}
            <button type="button"
              onClick={() => setFilters({ term: "", category: "", brand: "", season: "", material: "", size: "", color: "", status: "", warehouse: "" })}
              className="h-7 px-2 text-[12px] font-semibold text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
              مسح الكل
            </button>
            <span className="num ms-auto text-[12px] text-muted-foreground">
              المعروض {arabicCount(rows.length, { zero: "لا أصناف", one: "صنف ومقاس واحد", two: "صنفان ومقاسان", few: "أصناف ومقاسات", many: "صنفًا ومقاسًا" })}
            </span>
          </div>
        )}
      </section>

      <div className="min-h-0 flex-1">
        {stock.isError ? (
          <div role="alert" className="grid h-full place-items-center rounded-xl border border-border bg-white p-6 text-center">
            <div>
              <p className="font-semibold text-[#b3261e]">تعذّر تحميل بيانات المخزون</p>
              <p className="mt-1 text-[13px] text-muted-foreground">لم تُعرض أي أرقام حرصًا على الدقة. تحقق من الاتصال ثم أعد المحاولة.</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => stock.refetch()}>إعادة المحاولة</Button>
            </div>
          </div>
        ) : stock.isPending ? (
          <InventoryGridSkeleton />
        ) : firstDay ? (
          <div className="grid h-full place-items-center rounded-xl border border-border bg-white p-6 text-center">
            <div className="max-w-md">
              <h2 className="text-[16px] font-semibold">لسه مفيش بضاعة في المخزون</h2>
              <p className="mt-2 text-[14px] text-muted-foreground">البضاعة بتدخل من المشتريات بس — سجّل أول توريد وهتظهر أرصدته هنا لون × مقاس. أو استورد كميات افتتاحية من ملف.</p>
              <div className="mt-4 flex justify-center gap-2">
                <Button asChild><Link to="/cashier/purchases">تسجيل أول توريد من المشتريات</Link></Button>
                <Button asChild variant="outline"><Link to="/cashier/inventory/import">استيراد كميات افتتاحية</Link></Button>
              </div>
            </div>
          </div>
        ) : viewMode === "matrix" ? (
          <SizeMatrixTable rows={rows} onOpenModel={setDetailsOf} emptyHint={emptyHint} matchedOnly={matchedOnly} />
        ) : (
          <div className="h-full overflow-y-auto">
            <InventoryProductGrid rows={rows} matchedOnly={matchedOnly} onOpen={setDetailsOf}
              onShowLow={() => setFilters((f) => ({ ...f, status: "low" }))} />
          </div>
        )}
      </div>

      <footer className="flex shrink-0 flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
        <span>المعروض {arabicCount(rows.length, { zero: "لا أصناف", one: "صنف ومقاس واحد", two: "صنفان ومقاسان", few: "أصناف ومقاسات", many: "صنفًا ومقاسًا" })} — أرقام الملخص للمتجر كله ولا تتغير بالتصفية</span>
        <span className="ms-auto flex gap-2">
          <Button variant="outline" size="sm" className="h-9 bg-white" disabled={!canMarkdown}
            title={canMarkdown ? undefined : "اطلب من صاحب المتجر منحك صلاحية تخفيض الموسم"}
            data-testid={canMarkdown ? undefined : "season-markdown-readonly"}
            onClick={() => setMarkdownOpen(true)}><Percent className="h-4 w-4" />تخفيض موسم</Button>
          <Button asChild variant="outline" size="sm" className="h-9 bg-white">
            <Link to="/cashier/labels"><Printer className="h-4 w-4" />طباعة باركود</Link>
          </Button>
        </span>
      </footer>

      <ProductDetailsDialog product={openProduct} open={!!openProduct}
        onOpenChange={(open) => !open && setDetailsOf(null)} onMovements={setMovementsOf} />
      <SeasonMarkdownDialog open={markdownOpen} onOpenChange={setMarkdownOpen}
        seasons={seasons.data ?? []} brands={brands.data ?? []} />
      <VariantMovementsDialog open={!!movementsOf} onOpenChange={(open) => !open && setMovementsOf(null)}
        variant={movementsOf} warehouseId={warehouse} warehouseName={warehouseName ?? ""} />
    </div>
  );
}

// قائمة فارغة لا تعرض «الكل» كأنها اختيار حقيقي: معطّلة وتقول السبب،
// على نفس نمط صفحة المنتجات. أثناء التحميل تقول إنها تُحمَّل.
function FilterSelect({ label, allLabel, emptyLabel, loading = false, value, onChange, options }) {
  const empty = !loading && options.length === 0 && !value;
  const id = `inv-filter-${label.replace(/\s+/g, "-")}`;
  return (
    <div className="min-w-[128px] flex-[1_1_140px]">
      <label className={FIELD_LABEL} htmlFor={id}>{label}</label>
      <select id={id} aria-label={label} className={SEL} value={value}
        disabled={loading || empty}
        title={empty ? `${emptyLabel} — تُسجَّل من صفحة المنتج وتظهر هنا بعدها` : undefined}
        onChange={(e) => onChange(e.target.value)}>
        <option value="">{loading ? "جارٍ التحميل…" : empty ? emptyLabel : allLabel}</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

function Kpi({ label, value, basis }) {
  return (
    <div className="rounded-xl border border-border bg-white p-3 px-4">
      <p className="text-[12px] text-muted-foreground">{label}</p>
      <p className="num text-[24px] font-bold leading-8 text-foreground">{value}</p>
      {basis && <p className="text-[12px] text-muted-foreground">{basis}</p>}
    </div>
  );
}
