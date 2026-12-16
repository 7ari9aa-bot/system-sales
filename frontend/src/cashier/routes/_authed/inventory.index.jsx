import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  Download,
  HelpCircle,
  History,
  Info,
  LayoutGrid,
  Layers,
  Percent,
  Printer,
  TableProperties,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { useOptionalT } from "@/lib/i18n";
import { Button } from "@/cashier/components/ui/button";
import StockFilters from "@/cashier/components/inventory/StockFilters";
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
  { header: "حد إعادة الطلب", key: "threshold" },
  { header: "متوسط تكلفة الشراء", value: (v) => costLabel(v.buyPrice, (n) => n.toFixed(2)) },
  { header: "حالة التوفر", value: (v) => INVENTORY_STATUS[v.status]?.label ?? "—" },
];

const BTN =
  "h-auto gap-3 rounded-[10px] !rounded-2xl border border-border bg-card shadow-card px-4 py-2.5 text-[13px] font-medium !text-foreground !shadow-none transition-[box-shadow,border-color,background] duration-200 hover:!bg-card hover:!text-foreground hover:shadow-[0_4px_12px_rgba(59,58,54,.1)] active:!bg-[#F4F1EC] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#A94C08] border-border hover:border-primary";
const BTN_PRIMARY =
  "h-auto gap-3 rounded-[10px] border !bg-[#A94C08] px-4 py-2.5 text-[13px] font-semibold !text-white shadow-sm transition-all duration-200 hover:!bg-[#8F4006] hover:!text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#A94C08] border-primary hover:border-[#8F4006]";

export default function InventoryPage() {
  const t = useOptionalT();
  // الرابط بيحدد الحالة اللي القايمة تفتح عليها: داشبورد «قاربت على النفاد» بيفتح على النواقص.
  const { search } = useLocation();
  const [, setSearchParams] = useSearchParams();
  const [filters, setFiltersState] = useState({
    term: new URLSearchParams(search).get("q") ?? "",
    category: "",
    brand: "",
    season: "",
    material: "",
    size: "",
    color: "",
    status: statusFromSearch(search),
    warehouse: "",
  });
  const { term, category, brand, season, material, size, color, status, warehouse } = filters;
  // Search lives in the URL (?q=بيج) like the products page.
  const setFilters = (next) => {
    const value = typeof next === "function" ? next(filters) : next;
    setFiltersState(value);
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev);
        if (value.term) params.set("q", value.term);
        else params.delete("q");
        return params;
      },
      { replace: true },
    );
  };
  const [movementsOf, setMovementsOf] = useState(null);
  const [detailsOf, setDetailsOf] = useState(null);
  const [markdownOpen, setMarkdownOpen] = useState(false);
  // الموبايل بيفتح على البطاقات: مصفوفة المقاسات جدول 620px، فكانت بتوصل الشاشة عريضة
  // وتمرير أفقي ماله آخر، والبطاقات بتقرأ على 390px بلا تمرير. الزرار موجود في الحالتين.
  const [viewMode, setViewMode] = useState(() =>
    typeof window !== "undefined" && window.matchMedia?.("(max-width: 767px)")?.matches ? "grid" : "matrix",
  );
  const [showGuide, setShowGuide] = useState(() => {
    try {
      return localStorage.getItem("fihrist_stock_guide_open") === "true";
    } catch {
      return false;
    }
  });

  const toggleGuide = () => {
    setShowGuide((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("fihrist_stock_guide_open", String(next));
      } catch {}
      return next;
    });
  };

  // الفرع بيحدد رف مين: بلا اختيار الرقم مجموع كل الفروع، وده صح لمحل بفرع واحد وغلط أول ما يبقى
  // فيه فرع تاني — الرقم بيبقى إجمالي السلسلة والمالك فاكره رصيد الفرع اللي قدامه.
  const stock = useStock({ term, categoryId: category, brandId: brand, season, material, size, color, status, warehouseId: warehouse });
  const summary = useStockSummary(warehouse);
  const categories = useStockCategories();
  const brands = useBrands();
  const seasons = useStockSeasons();
  const materials = useStockMaterials();
  const warehouses = useStockWarehouses();
  const rows = stock.data ?? [];
  // سبب الفراغ الحقيقي (موسم مش مسجّل على المنتجات) بدل الرسالة العامة اللي بتضلّع المالك.
  const emptyHint = inventoryEmptyHint({ filters, rows });
  const totals = summary.data;
  const access = usePermissions();
  const canMarkdown = mayWrite(access, POS_OVERRIDE);
  const matchedOnly = Boolean(term.trim() || size || color || status);
  const openProduct = resolveOpenProduct(detailsOf, rows, { matchedOnly });

  return (
    <div className="-mx-2 -my-2 flex min-w-0 flex-col gap-3 overflow-x-hidden px-4 py-3 sm:-mx-3 bg-muted text-foreground">
      {/* ترويسة الشاشة مع شرح واضح ومبسط */}
      <header className="animate-inv-rise flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-heading text-[20px] font-semibold leading-tight">إدارة المخزون والجرد</h1>
            <button
              type="button"
              onClick={toggleGuide}
              className="inline-flex items-center gap-1 rounded-full border border-border rounded-2xl border border-border bg-card shadow-card px-2.5 py-1 text-[11px] font-semibold text-muted-foreground transition-colors hover:border-primary hover:text-primary"
              title="دليل توضيحي لكيفية إدارة المخزون"
            >
              <HelpCircle className="h-3.5 w-3.5 text-primary" />
              <span>دليل المبتدئين</span>
              {showGuide ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            </button>
          </div>
          <p className="mt-1.5 text-[13px] leading-relaxed text-muted-foreground">
            متابعة أرصدة البضاعة المتوفرة لكل مقاس ولون، والتنبيه التلقائي عند نقص الكميات، وسجل الحركات اليومية.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="outline"
            className={BTN}
            onClick={() => {
              exportCsv("المخزون.csv", EXPORT_COLUMNS, rows);
              toast.success(`تم تصدير ${rows.length} سطر مقاس ولون بنجاح`);
            }}
          >
            <Download className="h-4 w-4" />
            تصدير ملف CSV
          </Button>
          <Button asChild variant="outline" className={BTN}>
            <Link to="/cashier/inventory/import">
              <Upload className="h-4 w-4" />
              استيراد كميات من ملف
            </Link>
          </Button>
          <Button asChild variant="outline" className={BTN}>
            <Link to="/cashier/inventory/movements">
              <History className="h-4 w-4" />
              سجل حركة الأصناف
            </Link>
          </Button>
          <Button
            variant="outline"
            className={BTN}
            disabled={!canMarkdown}
            title={canMarkdown ? undefined : "اطلب من صاحب المتجر منحك صلاحية تخفيض الموسم"}
            data-testid={canMarkdown ? undefined : "season-markdown-readonly"}
            onClick={() => setMarkdownOpen(true)}
          >
            <Percent className="h-4 w-4" />
            تخفيض موسم
          </Button>
          <Button asChild variant="outline" className={BTN}>
            <Link to="/cashier/labels">
              <Printer className="h-4 w-4" />
              طباعة الباركود
            </Link>
          </Button>
          <Button asChild variant="ghost" className={BTN_PRIMARY}>
            <Link to="/cashier/inventory/stocktake">
              <ClipboardList className="h-4 w-4 shrink-0 !text-white" />
              <span className="!text-white font-semibold">بدء جرد فعلي</span>
            </Link>
          </Button>
        </div>
      </header>

      {/* دليل توضيحي مبسط لغير التقنيين (قابل للفتح والإغلاق) */}
      {showGuide && (
        <div className="rounded-2xl border p-4 shadow-sm border-primary/30 bg-[#FFFBF7] text-foreground">
          <div className="flex items-center gap-3 font-heading text-[14px] font-bold text-[#8F4006]">
            <Info className="h-4 w-4 text-primary" />
            <span>دليل إدارة المخزون لغير التقنيين:</span>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-3 text-[12px] leading-relaxed">
            <div className="rounded-xl border border-[#F2E8DC] p-4 bg-card">
              <p className="font-bold mb-1 text-foreground">1. مصفوفة المقاسات</p>
              <p className="text-muted-foreground">
                تعرض مقاسات وألوان كل موديل جنبًا إلى جنب. إذا نفد مقاس معين، ينبهك النظام فورًا بوجود <b className="text-rose-600">مقاسات ناقصة</b> لطلب مجموعة مقاسات جديدة.
              </p>
            </div>
            <div className="rounded-xl border border-[#F2E8DC] p-4 bg-card">
              <p className="font-bold mb-1 text-foreground">2. حد إعادة الطلب</p>
              <p className="text-muted-foreground">
                هو أقل كمية ترغب في الاحتفاظ بها من المقاس في المتجر. بمجرد أن تصل الكمية لهذا الرقم، يظهر تنبيه <b className="text-amber-600">منخفض</b> لشراء بضاعة قبل النفاد.
              </p>
            </div>
            <div className="rounded-xl border border-[#F2E8DC] p-4 bg-card">
              <p className="font-bold mb-1 text-foreground">3. الجرد الفعلي</p>
              <p className="text-muted-foreground">
                يقارن الأرقام المسجلة في النظام بما هو موجود في المتجر فعليًا. يمكنك فتح الجرد والعدّ أثناء استمرار البيع كالمعتاد دون أي تعطيل للمحل.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* لوحة المؤشرات والإحصائيات بلغة فصحى واضحة وشروحات مبسطة */}
      <div className="animate-inv-rise grid gap-3 [animation-delay:.1s] sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label={t("inv.piecesAll", "إجمالي القطع المتوفرة في المتجر (الكل)")}
          value={totals ? fmtInt(totals.pieces) : "…"}
          hint={t("inv.piecesHint", "المتجر بالكامل — لا يتغير بتصفيات البحث في الأسفل")}
        />
        <Stat
          label={t("inv.costAll", "قيمة المخزون بسعر الشراء (التكلفة، الكل)")}
          value={totals ? fmtMoneyShort(totals.costValue) : "…"}
          hint={
            totals?.unknownCost
              ? `${arabicCount(totals.unknownCost, { zero: "لا أصناف", one: "صنف واحد", two: "صنفان", few: "أصناف", many: "صنفًا" })} بدون تسجيل سعر التكلفة`
              : "المبلغ الإجمالي المدفوع لشراء البضاعة"
          }
        />
        <Stat
          label={t("inv.saleAll", "قيمة البيع الإجمالية المتوقعة (الكل)")}
          value={totals ? fmtMoneyShort(totals.retailValue) : "…"}
          hint="الإيراد المتوقع عند بيع كل الكميات الحالية"
        />
        <Stat
          label={t("inv.lowAll", "أصناف قاربت على النفاد (الكل)")}
          value={totals ? fmtInt(totals.alerts) : "…"}
          hint={totals ? `${arabicCount(totals.out, { zero: "لا أصناف نفدت", one: "صنف واحد نفد تمامًا", two: "صنفان نفدا تمامًا", few: "أصناف نفدت تمامًا", many: "صنفًا نفد تمامًا" })} • ${arabicCount(totals.low, { zero: "لا أصناف منخفضة", one: "صنف واحد منخفض", two: "صنفان منخفضان", few: "أصناف منخفضة", many: "صنفًا منخفضًا" })}` : ""}
        />
      </div>

      <div className="flex min-w-0 flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
        <StockFilters
          values={filters}
          onChange={setFilters}
          categories={categories.data ?? []}
          brands={brands.data ?? []}
          seasons={seasons.data ?? []}
          materials={materials.data ?? []}
          warehouses={warehouses.data ?? []}
        />
        </div>
        <div className="flex max-w-full items-center gap-1 overflow-x-auto rounded-xl border border-border rounded-2xl border border-border bg-card shadow-card p-1 shrink-0 self-start mt-1">
          <Button
            type="button"
            variant={viewMode === "matrix" ? "default" : "ghost"}
            size="sm"
            className="min-h-9 gap-3 text-xs font-semibold"
            aria-pressed={viewMode === "matrix"}
            onClick={() => setViewMode("matrix")}
          >
            <TableProperties className="h-3.5 w-3.5" />
            <span>مصفوفة المقاسات</span>
          </Button>
          <Button
            type="button"
            variant={viewMode === "grid" ? "default" : "ghost"}
            size="sm"
            className="min-h-9 gap-3 text-xs font-semibold"
            aria-pressed={viewMode === "grid"}
            onClick={() => setViewMode("grid")}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            <span>بطاقات الأصناف</span>
          </Button>
        </div>
      </div>

      {stock.isError ? (
        <div role="alert" className="rounded-2xl border p-4 text-[13px] border-border bg-card text-center">
          <p className="font-semibold text-rose-700">تعذّر تحميل بيانات المخزون</p>
          <p className="mt-1 text-muted-foreground">لم تُعرض أي أرقام حرصًا على الدقة. يُرجى التحقق من اتصال الإنترنت ثم إعادة المحاولة.</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => stock.refetch()}>
            إعادة المحاولة
          </Button>
        </div>
      ) : stock.isPending ? (
        <InventoryGridSkeleton />
      ) : (
        <>
          <p className="num text-[12px] text-muted-foreground">نتائج التصفيات: {arabicCount(rows.length, { zero: "لا أصناف ومقاسات معروضة", one: "صنف ومقاس واحد معروض", two: "صنفان ومقاسان معروضان", few: "أصناف ومقاسات معروضة", many: "صنفًا ومقاسًا معروضًا" })} في الأسفل — الأرقام في الأعلى للمتجر بالكامل.</p>
          {viewMode === "matrix" ? (
        <SizeMatrixTable rows={rows} onOpenModel={setDetailsOf} emptyHint={emptyHint} matchedOnly={matchedOnly} />
      ) : (
            <InventoryProductGrid rows={rows} matchedOnly={matchedOnly} onOpen={setDetailsOf} onShowLow={() => setFilters((f) => ({ ...f, status: "low" }))} />
          )}
        </>
      )}

      <ProductDetailsDialog
        product={openProduct}
        open={!!openProduct}
        onOpenChange={(open) => !open && setDetailsOf(null)}
        onMovements={setMovementsOf}
      />

      <SeasonMarkdownDialog
        open={markdownOpen}
        onOpenChange={setMarkdownOpen}
        seasons={seasons.data ?? []}
        brands={brands.data ?? []}
      />

      <VariantMovementsDialog
        open={!!movementsOf}
        onOpenChange={(open) => !open && setMovementsOf(null)}
        variant={movementsOf}
        warehouseId={warehouse}
        warehouseName={(warehouses.data ?? []).find((w) => w.id === warehouse)?.name ?? ""}
      />
    </div>
  );
}

function Stat({ label, value, hint }) {
  return (
    <div className="flex flex-col gap-3 rounded-[14px] border p-4 shadow-[0_1px_2px_rgba(59,58,54,.05)] border-border bg-card">
      <span className="text-[12px] font-medium text-muted-foreground">{label}</span>
      <span className="num text-[24px] font-semibold leading-none text-foreground">{value}</span>
      {hint && <span className="text-[11px] leading-relaxed text-muted-foreground">{hint}</span>}
    </div>
  );
}