import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Copy,
  Download,
  Image as ImageIcon,
  Layers,
  Loader2,
  LayoutGrid,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Tags,
  X,
  TableProperties,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { useBrands, useCategories } from "@/cashier/api/useCatalogWrite";
import {
  PAGE_SIZE,
  useBulkUpdateProducts,
  useCatalogPage,
  useDuplicateProduct,
  useSetProductStatus,
  useTaxonomyMutation,
  useTaxonomyOverview,
} from "@/cashier/api/useCatalogList";
import { catalogApi } from "@/cashier/api/catalogApi";
import { useStockSeasons } from "@/cashier/api/useStock";
import { PRODUCT_STATUS, formatPriceValue, priceRangeLabel } from "@/cashier/lib/productRows";
import { useIsMobile } from "@/hooks/use-mobile";
import { newProductHref } from "@/products/intake/intakeDraft";
import { arabicCount, fmtInt, fmtNumber } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { PRODUCTS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/9f08bfb9b_generated_f96caf77.jpg";


// صفحة المنتجات: سجل الكتالوج. المخزون له شاشته (أرصدة وحركات)، وهنا الموديلات نفسها:
// تبحث، تفلتر، تفتح للتعديل، تأرشف، أو ترجّع للبيع. عرض كروت مع مكان مخصص للصورة وعرض جدول بديل.

const PRIMARY =
  "inline-flex h-9 items-center gap-3 rounded-lg border px-4 text-[14px] font-bold transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0d5c52] border-[#17242b] bg-[#17242b] text-white! hover:bg-[#24333d] hover:border-[#24333d]";
const GHOST =
  "inline-flex h-9 items-center gap-3 rounded-lg border px-3 text-[14px] font-semibold transition-colors border-border bg-card text-foreground hover:border-primary hover:text-primary";
const FIELD =
  "h-9 min-w-0 rounded-lg border px-3 text-[14px] transition-[border-color,box-shadow] focus:shadow-[0_0_0_3px_rgba(13,92,82,.15)] border-border bg-card text-foreground outline-none focus:border-primary";
const SELECT = `${FIELD} text-start [text-align:start] min-w-[150px] flex-1 basis-[160px] truncate appearance-none pe-9 bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2216%22 height=%2216%22 viewBox=%220 0 24 24%22 fill=%22none%22 stroke=%22%23666%22 stroke-width=%222%22><path d=%22m6 9 6 6 6-6%22/></svg>')] bg-[position:left_0.75rem_center] bg-no-repeat`;
const TH = "sticky top-0 z-10 h-8 border-b border-border bg-card px-2.5 py-0 text-[12px] font-semibold text-start text-muted-foreground shadow-[0_1px_0_hsl(var(--border))]";
const TD = "h-[44px] border-b border-border px-3 py-1.5 text-[13px] align-middle text-start text-foreground";

const STATUS_ORDER = ["", "active", "draft", "archived"];
// The one default view. Clearing filters returns HERE — it used to jump to
// status "" (all statuses), so "clear" silently changed what the page shows
// (drafts/archived appeared) instead of resetting it.
const DEFAULT_FILTERS = { term: "", categoryId: "", brandId: "", season: "", status: "active", sort: "newest" };

// صورة المنتج في الكارت: مكانها محجوز بنفس المقاس دايمًا (aspect موحّد) فالكروت
// قد بعضها، وأثناء التحميل بيظهر هيكل نابض بدل فراغ أبيض، ولو الصورة وقعت
// بيظهر بديل «لا توجد صورة» بدل أيقونة صورة مكسورة. القص موحّد object-cover.
function ProductCardImage({ row, t, priority = false, pending = false }) {
  // No effect resetting to "loading": a cached image can fire onLoad before
  // effects run, and the reset then stranded it on the placeholder until a
  // view switch remounted it. Remount per URL via key at the call site.
  const [state, setState] = useState(row.imageUrl ? "loading" : "none");
  // While the catalog read is still settling, a missing imageUrl is not yet
  // "no image" — show the loading skeleton, never the no-image claim first.
  if (!row.imageUrl && pending) {
    return <span aria-hidden="true" className="absolute inset-0 flex animate-pulse items-center justify-center bg-muted text-muted-foreground"><ImageIcon className="h-8 w-8 stroke-[1.5]" /></span>;
  }
  if (!row.imageUrl || state === "error") {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-4 text-center transition-colors group-hover:bg-[#f1f4f5]">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-border shadow-xs transition-colors group-hover:border-primary/50 group-hover:text-primary bg-card text-muted-foreground">
          <ImageIcon className="h-6 w-6 stroke-[1.75]" />
        </div>
        <span className="text-[11px] font-semibold text-muted-foreground group-hover:text-foreground">
          {t("catalog.imagePlaceholder", "لا توجد صورة")}
        </span>
      </div>
    );
  }
  return (
    <>
      {state === "loading" && (
        <span aria-hidden="true" className="absolute inset-0 flex animate-pulse items-center justify-center bg-muted text-muted-foreground">
          <ImageIcon className="h-8 w-8 stroke-[1.5]" />
        </span>
      )}
      <img
        ref={(el) => { if (el?.complete && el.naturalWidth > 0 && state !== "ready") setState("ready"); }}
        src={row.imageUrl}
        alt={row.title || ""}
        onLoad={() => setState("ready")}
        onError={() => setState("error")}
        className={`h-full w-full object-cover object-center transition-all duration-300 group-hover:scale-105 ${state === "ready" ? "opacity-100" : "opacity-0"}`}
        loading={priority ? "eager" : "lazy"}
        fetchPriority={priority ? "high" : undefined}
        decoding="async"
      />
    </>
  );
}

export default function ProductsCatalogPage() {
  // Optional: unit tests render this page without a provider and must keep
  // the Arabic source strings (the t() fallbacks below).
  const t = useOptionalT();
  // على الموبايل «إضافة منتج» بيفتح الإدخال السريع بعرض الشاشة، وعلى الديسكتوب النموذج الكامل.
  const addHref = newProductHref(useIsMobile());
  // Search lives in the URL (?q=بيج) so refresh/share/back keep it.
  const [searchParams, setSearchParams] = useSearchParams();
  const [filters, setFilters] = useState(() => ({ ...DEFAULT_FILTERS, term: searchParams.get("q") ?? "" }));
  const [page, setPage] = useState(0);
  const [confirming, setConfirming] = useState(null);
  const [viewMode, setViewMode] = useState(() => {
    try {
      return localStorage.getItem("fihrist_catalog_view_mode") || "cards";
    } catch {
      return "cards";
    }
  });

  const changeViewMode = (mode) => {
    setViewMode(mode);
    try {
      localStorage.setItem("fihrist_catalog_view_mode", mode);
    } catch {}
  };

  // البحث بيتأخر شوية عشان كل حرف مايعملش طلب لوحده
  const [typed, setTyped] = useState("");
  const products = useCatalogPage({ ...filters, term: typed }, page);
  const categories = useCategories();
  const brands = useBrands();
  const seasons = useStockSeasons();
  const setStatus = useSetProductStatus();
  const bulkUpdate = useBulkUpdateProducts();
  const duplicate = useDuplicateProduct();
  const taxonomyMutation = useTaxonomyMutation();
  const navigate = useNavigate();
  // Selection is page-scoped: changing filters/page clears it (model), so a
  // bulk edit can never touch products the merchant no longer sees.
  const [selected, setSelected] = useState(() => new Set());
  const [dialog, setDialog] = useState(null); // taxonomy|export|bulkPrice|bulkCategory|bulkSeason
  const taxonomy = useTaxonomyOverview(dialog === "taxonomy");
  const access = usePermissions();
  const canWrite = mayWrite(access, PRODUCTS_WRITE);
  const writeTitle = canWrite ? undefined : t("catalog.writeGate", "اطلب من صاحب المتجر أن يفتح لك صلاحية إضافة المنتجات وأرشفتها");

  const rows = products.data?.rows ?? [];
  const total = products.data?.total ?? 0;
  // An empty page is an assertion, so it waits for the authoritative read:
  // right after saving a product this page holds the CACHED empty page while
  // the invalidated query refetches (isLoading already false), and it used
  // to assert "لا توجد منتجات في الكتالوج بعد" + "0 منتج مطابق" until the
  // refetch landed (UX pass Part 2, finding 11). Rows already on screen
  // stay through a background refetch — only the empty/zero claim waits.
  const pagePending = rows.length === 0 && (products.isLoading || products.isFetching);
  // Stale results must say so: placeholderData keeps the previous page on
  // screen while typing/filtering refetches, and with no indicator the old
  // rows read as the answer to the new search (live15).
  const refreshing = rows.length > 0 && (typed !== filters.term || products.isFetching);
  const countsPending = !products.data || pagePending;
  const from = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const to = page * PAGE_SIZE + rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  // A category id resolves to its name, including ids merged away by the dedupe
  // (a product filed under a sibling "أحذية" row still shows "أحذية").
  const categoryName = useMemo(
    () => new Map((categories.data ?? []).flatMap((c) => (c.ids ?? [c.id]).map((id) => [String(id), c.name]))),
    [categories.data],
  );
  const brandName = useMemo(() => new Map((brands.data ?? []).map((b) => [String(b.id), b.name])), [brands.data]);

  // أي تغيير في فلتر بيرجّعك لأول صفحة: الصفحة القديمة مش موجودة في النتيجة الجديدة.
  const patch = (next) => {
    setFilters((f) => ({ ...f, ...next }));
    setPage(0);
    setSelected(new Set());
  };
  const goPage = (next) => {
    setPage(next);
    setSelected(new Set());
  };
  const toggleSelected = (id, on) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  const clearFilters = () => {
    setTyped("");
    setFilters(DEFAULT_FILTERS);
    setPage(0);
    setSelected(new Set());
  };
  const isFiltered = Boolean(filters.term || filters.categoryId || filters.brandId || filters.season || filters.status !== DEFAULT_FILTERS.status);

  useEffect(() => {
    const id = setTimeout(() => {
      setTyped(filters.term);
      setPage(0);
      setSearchParams(filters.term ? { q: filters.term } : {}, { replace: true });
    }, 300);
    return () => clearTimeout(id);
  }, [filters.term]);

  const confirmTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(confirmTimer.current), []);

  async function changeStatus(row, status) {
    if (!canWrite) {
      toast.error(t("catalog.archiveGate", "اطلب من صاحب المتجر أن يفتح لك صلاحية أرشفة المنتجات."));
      return;
    }
    if (confirming !== row.id) {
      // Armed confirm disarms itself: a stray click minutes later must not
      // archive the product (deep-audit D-13).
      setConfirming(row.id);
      window.clearTimeout(confirmTimer.current);
      confirmTimer.current = window.setTimeout(() => setConfirming(null), 4000);
      return;
    }
    window.clearTimeout(confirmTimer.current);
    setConfirming(null);
    try {
      await setStatus.mutateAsync({ id: row.id, status });
      toast.success(status === "archived"
        ? t("catalog.toastArchived", { title: row.title, _fallback: `تم أرشفة «${row.title}» وخرج من قائمة البيع` })
        : t("catalog.toastRestored", { title: row.title, _fallback: `أُعيد «${row.title}» للبيع` }));
    } catch (e) {
      toast.error(e?.message ?? t("catalog.toastStatusError", "تعذّر تغيير حالة المنتج"));
    }
  }

  const selectedIds = [...selected];
  const intentKey = (prefix) =>
    `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

  async function runBulk(input, successText) {
    try {
      const out = await bulkUpdate.mutateAsync({
        productIds: selectedIds,
        idempotencyKey: intentKey(`bulk-${input.action}`),
        ...input,
      });
      toast.success(successText(out));
      setSelected(new Set());
      setDialog(null);
      return out;
    } catch (e) {
      toast.error(e?.message ?? t("catalog.bulkError", "تعذّر تنفيذ التعديل الجماعي"));
      return null;
    }
  }

  async function duplicateRow(row) {
    if (!canWrite) return;
    try {
      const copy = await duplicate.mutateAsync({
        id: row.id,
        copyImages: false,
        idempotencyKey: intentKey(`duplicate-${row.id}`),
      });
      toast.success(
        t("catalog.toastDuplicated", {
          title: row.title,
          _fallback: `نُسخ «${row.title}» كمسودة بأكواد وباركود جدد — عدّل الاسم والصورة ثم انشر`,
        }),
      );
      if (copy?.id) navigate(`/cashier/products/${copy.id}/edit`);
    } catch (e) {
      toast.error(e?.message ?? t("catalog.duplicateError", "تعذّر نسخ المنتج"));
    }
  }

  const stale = rows.length > 0 && products.isError;

  return (
    <div
      // Model page (HAMED 2026-12-24): white canvas, no grey/beige, fills
      // the screen like the homepage. The cashier island tokens are warm,
      // so this page re-points the neutral roles at natural neutrals and
      // teal (DESIGN.md) for its subtree only. Negative margins cancel
      // DashboardLayout's main padding (same pattern as Orders); the
      // explicit height (viewport minus the mobile shell header) bounds
      // the page so hero/filters/pagination stay put and only the
      // catalog scrolls. If the shell padding for /cashier changes,
      // these offsets must change with it.
      style={{ height: "calc(100dvh - var(--products-shell-offset))" }}
      className="-m-4 flex min-h-0 flex-col bg-white text-foreground [--products-shell-offset:48px] [--background:0_0%_100%] [--foreground:215_25%_13%] [--card:0_0%_100%] [--card-foreground:215_25%_13%] [--muted:210_14%_96%] [--muted-foreground:210_9%_40%] [--border:210_14%_88%] [--primary:174_62%_26%] sm:-m-6 lg:-m-7 lg:[--products-shell-offset:0px]"
    >
      <div className="flex min-h-0 w-full flex-1 flex-col gap-3 px-4 py-4 sm:px-6 lg:p-7">
        <header className="flex shrink-0 flex-wrap items-center gap-4">
          <img
            src={HERO_IMAGE}
            alt={t("catalog.heroAlt", "رف ملابس في المحل")}
            loading="eager"
            fetchPriority="high"
            decoding="async"
            className="hidden h-[56px] w-[88px] shrink-0 rounded-xl border border-border object-cover object-center sm:block xl:h-[72px] xl:w-[112px]"
          />
          <div className="min-w-0 flex-1">
            <h1 className="font-heading text-[20px] font-bold leading-snug text-foreground">{t("products.title", "المنتجات")}</h1>
            <p className="mt-1 line-clamp-2 max-w-[620px] text-[13px] leading-relaxed text-muted-foreground">
              {countsPending ? t("catalog.loading", "جارٍ تحميل المنتجات…") : total === 0 ? t("catalog.summaryEmpty", "لا منتجات بعد — ابدأ بتعريف أول منتج") : t("catalog.summary", { total: fmtInt(total), from: fmtInt(from), to: fmtInt(to), page: fmtInt(page + 1), pages: fmtInt(pages), _fallback: `${arabicCount(total, { zero: "لا منتجات", one: "منتج واحد", two: "منتجان", few: "منتجات", many: "منتجًا" })} · يُعرض ${fmtInt(from)}–${fmtInt(to)} · الكميات تُسجَّل من المشتريات` })}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center rounded-xl border p-1 shadow-xs border-border bg-card">
              <button
                type="button"
                onClick={() => changeViewMode("cards")}
                className={`inline-flex min-h-9 items-center gap-3 rounded-lg px-3 py-1.5 text-[12px] font-bold transition-all ${
                  viewMode === "cards"
                    ? "bg-[#0d5c52] text-white shadow-xs"
                    : "text-muted-foreground hover:text-foreground hover:bg-muted"
                }`}
                title={t("catalog.viewCards", "عرض البطاقات")}
                aria-pressed={viewMode === "cards"}
              >
                <LayoutGrid className="h-3.5 w-3.5" />
                <span>{t("catalog.cards", "بطاقات")}</span>
              </button>
              <button
                type="button"
                onClick={() => changeViewMode("table")}
                className={`inline-flex min-h-9 items-center gap-3 rounded-lg px-3 py-1.5 text-[12px] font-bold transition-all ${
                  viewMode === "table"
                    ? "bg-[#0d5c52] text-white shadow-xs"
                    : "text-muted-foreground hover:text-foreground hover:bg-muted"
                }`}
                title={t("catalog.viewTable", "عرض الجدول")}
                aria-pressed={viewMode === "table"}
              >
                <TableProperties className="h-3.5 w-3.5" />
                <span>{t("catalog.table", "جدول")}</span>
              </button>
            </div>
            <button
              type="button"
              onClick={() => setDialog("taxonomy")}
              disabled={!canWrite}
              title={writeTitle}
              className={`${GHOST} disabled:cursor-not-allowed disabled:opacity-50`}
            >
              <Tags className="h-4 w-4" /> {t("catalog.taxonomy", "التصنيفات والعلامات")}
            </button>
            <button
              type="button"
              onClick={() => setDialog("export")}
              disabled={!canWrite}
              title={writeTitle}
              className={`${GHOST} disabled:cursor-not-allowed disabled:opacity-50`}
            >
              <Download className="h-4 w-4" /> {t("catalog.export", "تصدير")}
            </button>
            <Link
              to="/cashier/inventory/import"
              className={`${GHOST} ${canWrite ? "" : "pointer-events-none opacity-50"}`}
              aria-disabled={!canWrite}
              title={writeTitle}
            >
              <Upload className="h-4 w-4" /> {t("catalog.importExcel", "استيراد Excel")}
            </Link>
            <Link
              to={addHref}
              data-testid={canWrite ? "catalog-add-product" : "catalog-add-product-readonly"}
              className={`${PRIMARY} ${canWrite ? "" : "pointer-events-none opacity-50"}`}
              aria-disabled={!canWrite}
              title={writeTitle}
            >
              <Plus className="h-4 w-4" /> {t("products.add", "إضافة منتج")}
            </Link>
          </div>
        </header>

        <div className="shrink-0">
          <div className="scrollbar-thin flex flex-nowrap items-center gap-2 overflow-x-auto pb-0.5">
            <div className="relative min-w-[240px] flex-[2_1_300px]">
              <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <input
                value={filters.term}
                onChange={(e) => patch({ term: e.target.value })}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); setTyped(filters.term); setPage(0); } }}
                placeholder={t("catalog.searchPlaceholder", "ابحث بالاسم أو اللون أو المقاس أو الكود")}
                className={`${FIELD} w-full ps-9`}
                aria-label={t("catalog.searchLabel", "بحث في المنتجات")}
              />
              {filters.term && (
                <button type="button" aria-label={t("catalog.clearSearch", "مسح البحث")} onClick={() => patch({ term: "" })} className="absolute end-2 top-5 -translate-y-1/2 rounded-full p-1 text-muted-foreground hover:text-foreground">
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
            <select value={filters.status} onChange={(e) => patch({ status: e.target.value })} className={SELECT} aria-label={t("catalog.status", "الحالة")}>
              {STATUS_ORDER.map((value) => (
                <option key={value || "all"} value={value}>
                  {value ? t(PRODUCT_STATUS[value].labelKey, PRODUCT_STATUS[value].label) : t("catalog.allStatuses", "كل الحالات")}
                </option>
              ))}
            </select>
            <select value={filters.categoryId} disabled={!categories.data?.length} title={!categories.data?.length ? t("catalog.noCategories", "لا تصنيفات بعد") : undefined} onChange={(e) => patch({ categoryId: e.target.value })} className={`${SELECT} disabled:cursor-not-allowed disabled:opacity-50`} aria-label={t("catalog.category", "التصنيف")}>
              <option value="">{categories.isLoading ? t("catalog.filterLoading", "جارٍ التحميل…") : categories.data?.length ? t("catalog.allCategories", "كل التصنيفات") : t("catalog.noCategories", "لا تصنيفات بعد")}</option>
              {(categories.data ?? []).map((c) => (
                <option key={c.id} value={String(c.id)}>{c.name}</option>
              ))}
            </select>
            <select value={filters.brandId} disabled={!brands.data?.length} title={!brands.data?.length ? t("catalog.noBrands", "لا علامات تجارية بعد") : undefined} onChange={(e) => patch({ brandId: e.target.value })} className={`${SELECT} disabled:cursor-not-allowed disabled:opacity-50`} aria-label={t("catalog.brand", "العلامة التجارية")}>
              <option value="">{brands.isLoading ? t("catalog.filterLoading", "جارٍ التحميل…") : brands.data?.length ? t("catalog.allBrands", "كل العلامات التجارية") : t("catalog.noBrands", "لا علامات تجارية بعد")}</option>
              {(brands.data ?? []).map((b) => (
                <option key={b.id} value={String(b.id)}>{b.name}</option>
              ))}
            </select>
            <select value={filters.season} disabled={!seasons.data?.length} title={!seasons.data?.length ? t("catalog.noSeasons", "لا مواسم بعد") : undefined} onChange={(e) => patch({ season: e.target.value })} className={`${SELECT} disabled:cursor-not-allowed disabled:opacity-50`} aria-label={t("catalog.season", "الموسم")}>
              <option value="">{seasons.isLoading ? t("catalog.filterLoading", "جارٍ التحميل…") : seasons.data?.length ? t("catalog.allSeasons", "كل المواسم") : t("catalog.noSeasons", "لا مواسم بعد")}</option>
              {(seasons.data ?? []).map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <select value={filters.sort} onChange={(e) => patch({ sort: e.target.value })} className={SELECT} aria-label={t("catalog.sort", "الترتيب")}>
              <option value="newest">{t("catalog.sortNewest", "الأحدث أولًا")}</option>
              <option value="oldest">{t("catalog.sortOldest", "الأقدم أولًا")}</option>
              <option value="name">{t("catalog.sortNameAsc", "الاسم (أ – ي)")}</option>
              <option value="price">{t("catalog.sortPriceAsc", "السعر (الأقل)")}</option>
              <option value="price_desc">{t("catalog.sortPriceDesc", "السعر (الأعلى)")}</option>
            </select>
          </div>
        </div>

        <div aria-busy={refreshing || pagePending} className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[18px] border border-border bg-card shadow-[0_1px_2px_rgba(23,36,43,.05)]">
          {stale && (
            <div role="alert" className="flex shrink-0 flex-wrap items-center gap-3 border-b border-[#e8c9c9] bg-[#fde7e7] px-4 py-2 text-[13px] font-semibold text-[#b3261e]">
              <span>{t("catalog.stale", "تعذّر تحديث قائمة المنتجات — المعروض قديم.")}</span>
              <span className="font-normal">{t("catalog.staleBody", "المنتجات موجودة، التحميل توقف.")}</span>
              <button type="button" onClick={() => products.refetch()} className="ms-auto inline-flex h-8 items-center gap-2 rounded-lg border border-border bg-card px-3 text-[12px] font-semibold text-foreground">
                <RotateCcw className="h-3.5 w-3.5" /> {t("catalog.retry", "حاول مرة أخرى")}
              </button>
            </div>
          )}
          {selected.size > 0 && (
            <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-[#eef4f3] px-4 py-2" role="region" aria-label={t("catalog.bulkBar", "إجراءات جماعية")}>
              <span className="text-[13px] font-bold">
                {t("catalog.bulkSelected", { n: fmtInt(selected.size), _fallback: "محدد: {n} منتجًا" })}
              </span>
              <button type="button" disabled={!canWrite || bulkUpdate.isPending} title={writeTitle} onClick={() => setDialog("bulkPrice")} className={`${GHOST} h-8 px-3 text-[12px] disabled:opacity-50`}>
                {t("catalog.bulkPrice", "تعديل السعر")}
              </button>
              <button type="button" disabled={!canWrite || bulkUpdate.isPending} title={writeTitle} onClick={() => setDialog("bulkCategory")} className={`${GHOST} h-8 px-3 text-[12px] disabled:opacity-50`}>
                {t("catalog.bulkCategory", "نقل لتصنيف")}
              </button>
              <button type="button" disabled={!canWrite || bulkUpdate.isPending} title={writeTitle} onClick={() => setDialog("bulkSeason")} className={`${GHOST} h-8 px-3 text-[12px] disabled:opacity-50`}>
                {t("catalog.bulkSeason", "تغيير الموسم")}
              </button>
              <Link
                to={`/cashier/labels?products=${selectedIds.join(",")}`}
                className={`${GHOST} h-8 px-3 text-[12px]`}
              >
                {t("catalog.bulkLabels", "طباعة ملصقات")}
              </Link>
              <button
                type="button"
                disabled={!canWrite || bulkUpdate.isPending}
                title={writeTitle}
                onClick={() =>
                  runBulk({ action: "archive" }, (out) =>
                    t("catalog.toastBulkArchived", { n: fmtInt(out.product_count), _fallback: "أُرشف {n} منتجًا — يمكن إعادتها من فلتر «مؤرشف»" }),
                  )
                }
                className="inline-flex h-8 items-center rounded-lg border border-border bg-card px-3 text-[12px] font-semibold text-[#b3261e] disabled:opacity-50"
              >
                {t("catalog.archive", "أرشفة")}
              </button>
              <button type="button" onClick={() => setSelected(new Set())} className={`${GHOST} ms-auto h-8 px-3 text-[12px]`}>
                {t("catalog.bulkClear", "إلغاء التحديد")}
              </button>
            </div>
          )}
          {refreshing && !stale && (
            <div role="status" className="flex shrink-0 items-center gap-2 border-b border-border bg-muted/60 px-4 py-2 text-[12px] font-semibold text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
              {t("catalog.refreshing", "جارٍ تحديث النتائج…")}
            </div>
          )}
          {products.isError && rows.length === 0 ? (
            // A failed load is not an empty catalog: saying "no products"
            // here tells the owner their products are gone.
            <div role="alert" className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 overflow-y-auto p-4 text-center">
              <p className="text-[15px] font-semibold text-foreground">{t("catalog.loadError", "تعذّر تحميل المنتجات")}</p>
              <p className="max-w-[420px] text-[13px] text-muted-foreground">
                {t("catalog.loadErrorBody", "المنتجات موجودة، لكن التحميل توقف. تأكد من الاتصال وحاول مرة أخرى.")}
              </p>
              <button type="button" onClick={() => products.refetch()} className={PRIMARY}>
                <RotateCcw className="h-4 w-4" /> {t("catalog.retry", "حاول مرة أخرى")}
              </button>
            </div>
          ) : pagePending ? (
            <div className="scrollbar-thin grid min-h-0 flex-1 auto-rows-[minmax(min-content,1fr)] grid-cols-[repeat(auto-fit,minmax(min(240px,100%),1fr))] gap-3 overflow-y-auto p-4" role="status" aria-label={t("catalog.loading", "جارٍ تحميل المنتجات…")}>
              {Array.from({ length: 10 }).map((_, i) => (
                <div key={i} aria-hidden="true" className="flex flex-col overflow-hidden rounded-2xl border border-border">
                  <div className="min-h-[132px] flex-1 animate-pulse bg-muted" />
                  <div className="space-y-2 p-4"><div className="h-4 w-3/4 animate-pulse rounded bg-muted" /><div className="h-3 w-1/2 animate-pulse rounded bg-muted" /></div>
                </div>
              ))}
            </div>
          ) : rows.length === 0 && viewMode !== "table" ? (
            <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 overflow-y-auto p-6 text-center">
              {(() => {
                // First use and filtered-out are different empties: the
                // default status filter is "active", so a shop whose
                // products are all drafts/archived must be offered the
                // way out (clear filters), not told it has no products.
                const filtered = isFiltered;
                return (
                  <>
                    <p className="text-[15px] font-semibold text-foreground">
                      {filtered ? t("catalog.emptyFiltered", "لا يوجد منتج مطابق للبحث والفلاتر") : t("catalog.empty", "لا توجد منتجات معروضة للبيع بعد")}
                    </p>
                    <p className="max-w-[420px] text-[13px] text-muted-foreground">
                      {filtered
                        ? t("catalog.emptyFilteredBody", "جرّب كلمة بحث أخرى، أو امسح البحث والمرشحات للعودة إلى العرض الافتراضي.")
                        : t("catalog.emptyBody", "ابدأ بإضافة منتج واحد، أو استورد ملف Excel يحتوي على منتجاتك كلها. إن كانت لديك منتجات مسودة أو مؤرشفة، فاعرض كل الحالات لرؤيتها.")}
                    </p>
                    <div className="flex flex-wrap justify-center gap-3">
                      <Link to={addHref} data-testid="catalog-add-product-empty" className={PRIMARY}><Plus className="h-4 w-4" /> {t("products.add", "إضافة منتج")}</Link>
                      {filtered ? (
                        <button type="button" className={GHOST} onClick={clearFilters}>
                          {t("catalog.clearFilters", "مسح البحث والتصفيات")}
                        </button>
                      ) : (
                        <>
                          <button type="button" className={GHOST} onClick={() => patch({ status: "" })}>
                            {t("catalog.showAllStatuses", "اعرض كل الحالات")}
                          </button>
                          <Link to="/cashier/inventory/import" className={GHOST}><Upload className="h-4 w-4" /> {t("catalog.importExcel", "استيراد من ملف Excel")}</Link>
                        </>
                      )}
                    </div>
                    {!filtered && (
                    <ol className="grid w-full max-w-[760px] gap-3 text-start sm:grid-cols-3">
                      {[
                        [t("catalog.stepDefine", "عرّف منتجاتك"), t("catalog.stepDefineBody", "الاسم والصورة وسعر البيع والألوان × المقاسات — من غير كميات.")],
                        [t("catalog.stepStock", "سجّل البضاعة"), t("catalog.stepStockBody", "الكميات تدخل من المشتريات «وصلت بضاعة» فقط.")],
                        [t("catalog.stepLabels", "اطبع الملصقات"), t("catalog.stepLabelsBody", "باركود لكل تركيبة من صفحة طباعة الباركود.")],
                      ].map(([title, body], i) => (
                        <li key={title} className="rounded-xl border border-border bg-card px-4 py-3">
                          <span>
                            <span className="grid h-7 w-7 place-items-center rounded-full bg-primary/10 text-[12px] font-bold text-primary tabular-nums">{i + 1}</span>
                            <p className="mt-2 text-[14px] font-semibold leading-5">{title}</p>
                          </span>
                          <p className="mt-2 text-[12px] leading-[18px] text-muted-foreground">{body}</p>
                        </li>
                      ))}
                    </ol>
                    )}
                  </>
                );
              })()}
            </div>
          ) : viewMode === "cards" ? (
            /* عرض البطاقات مع مساحة بارزة للصورة */
            <div className={`scrollbar-thin grid min-h-0 flex-1 auto-rows-[minmax(min-content,1fr)] grid-cols-[repeat(auto-fit,minmax(min(240px,100%),1fr))] gap-3 overflow-y-auto p-4 transition-opacity ${refreshing ? "opacity-60" : ""}`}>
              {rows.map((row, index) => (
                <div
                  key={row.id}
                  className={`group relative flex min-h-0 flex-col overflow-hidden rounded-xl border bg-card transition-colors hover:bg-[#f7fafa] ${selected.has(row.id) ? "border-[#0d5c52] shadow-[inset_0_0_0_1px_#0d5c52]" : "border-border hover:border-[#cfdadd]"}`}> {/* مكان الصورة المخصص للمنتج */} <Link to={`/cashier/products/${row.id}/edit`} className="relative block min-h-[132px] w-full flex-1 overflow-hidden border-b border-border bg-[#f1f4f5]"
                    title={t("catalog.editProduct", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: `تعديل ${row.title || "المنتج"}` })}
                  >
                    <ProductCardImage key={row.imageUrl || "none"} row={row} t={t} priority={index < 10} pending={products.isFetching} />

                    {/* شارة الحالة أعلى اليمين */}
                    <span
                      className={`absolute top-2.5 start-2.5 inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                        (PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).tone
                      }`}
                    >
                      {t((PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).labelKey, (PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).label)}
                    </span>

                  </Link>
                  <input
                    type="checkbox"
                    checked={selected.has(row.id)}
                    onChange={(e) => toggleSelected(row.id, e.target.checked)}
                    aria-label={t("catalog.selectProduct", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "تحديد {title}" })}
                    className="absolute end-2 top-2 h-[22px] w-[22px] cursor-pointer accent-[#0d5c52]"
                  />

                  {/* تفاصيل الموديل الأساسية */}
                  <div className="flex shrink-0 flex-col p-3">
                    <div>
                      <Link
                        to={`/cashier/products/${row.id}/edit`}
                        className="line-clamp-2 min-h-[40px] text-[14px] font-bold leading-5 text-foreground transition-colors hover:text-primary"
                        title={row.title || t("catalog.unnamed", "بلا اسم")}
                      >
                        {row.title || t("catalog.unnamed", "بلا اسم")}
                      </Link>

                      <div className="mt-1 flex flex-col gap-0.5 text-[12px] leading-[18px] text-muted-foreground">
                        <span className="flex items-center gap-1 truncate font-medium" title={row.skus.join("، ")}>
                          {row.skus[0] ? (
                            <>
                              <span className="whitespace-nowrap">{t("catalog.variantSku", "كود تركيبة:")} </span>
                              <bdi className="font-mono">{row.skus[0]}</bdi>
                            </>
                          ) : t("catalog.noSku", "لا كود تركيبة بعد")}
                        </span>
                        {(() => {
                          const parts = [
                            (categoryName.get(row.categoryId) ?? "").replace(/^ملابس /, ""),
                            brandName.get(row.brandId),
                            row.season,
                            row.material,
                          ].filter(Boolean);
                          return parts.length ? (
                            <span className="truncate" title={parts.join(" · ")}>{parts.join(" · ")}</span>
                          ) : null;
                        })()}
                      </div>
                    </div>

<div className="mt-auto flex flex-wrap items-baseline justify-between gap-2 border-t border-border pt-2">
                      <div className="flex items-baseline gap-1.5">
                        <span className="whitespace-nowrap text-[16px] font-bold leading-6 tabular-nums text-foreground">
                          {priceRangeLabel(row, (n) => formatPriceValue(fmtNumber, n))}
                        </span>
                      </div>
                      <span className="inline-flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-md border border-border bg-card px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">
                        <Layers className="h-3 w-3 text-muted-foreground" />
                        {row.matchedOnly && (
                          <span className="shrink-0 whitespace-nowrap rounded-full bg-[#fdf0d8] px-2 py-0.5 text-[10.5px] font-bold text-[#92600a]">
                            {t("catalog.matchedOnlyBadge", { n: fmtInt(row.variantCount), total: fmtInt(row.totalVariantCount), _fallback: "المطابق فقط: {n} من {total}" })}
                          </span>
                        )}
                        <span className="whitespace-nowrap">{t("catalog.variantsCount", { n: fmtInt(row.variantCount), _fallback: arabicCount(row.variantCount, { zero: "لا تركيبات", one: "تركيبة واحدة", two: "تركيبتان", few: "تركيبات", many: "تركيبة" }) })}</span>
                      </span>
                    </div>
                  </div>

                  {/* الإجراءات السريعة */}
                  <div className="flex items-center gap-2 px-3 pb-3 bg-card">
                    <Link
                      to={`/cashier/products/${row.id}/edit`}
                      className="inline-flex min-h-9 flex-1 items-center justify-center gap-3 rounded-lg border py-1.5 text-[12px] font-semibold transition-colors border-border bg-card text-foreground hover:border-primary hover:text-primary"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      {t("catalog.edit", "تعديل")}
                    </Link>
                    <button
                      type="button"
                      disabled={!canWrite || duplicate.isPending}
                      title={canWrite ? t("catalog.duplicate", "نسخ كمنتج جديد (أكواد جديدة، بلا كميات)") : writeTitle}
                      aria-label={t("catalog.duplicateLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "نسخ {title}" })}
                      onClick={() => duplicateRow(row)}
                      className="inline-flex min-h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors hover:border-primary hover:text-primary disabled:opacity-50"
                    >
                      <Copy className="h-3.5 w-3.5" />
                    </button>
                    {row.status === "archived" ? (
                      <button
                        type="button"
                        disabled={!canWrite} title={writeTitle} onClick={() => changeStatus(row, "active")}
                        aria-label={confirming === row.id ? t("catalog.confirmRestoreLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "تأكيد إعادة {title} إلى البيع" }) : t("catalog.restoreLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "رجّع {title} للبيع" })}
                        className="inline-flex min-h-9 shrink-0 items-center gap-1 whitespace-nowrap rounded-lg border border-[#a9d8bc] bg-[#e2f3e8] px-2.5 py-1.5 text-[12px] font-semibold text-[#177245] transition-colors hover:border-[#177245]"
                      >
                        <RotateCcw className="h-3.5 w-3.5 shrink-0" />
                        {confirming === row.id ? t("catalog.confirm", "تأكيد؟") : t("catalog.restore", "إعادته إلى البيع")}
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={!canWrite} title={writeTitle} onClick={() => changeStatus(row, "archived")}
                        aria-label={confirming === row.id ? t("catalog.confirmArchiveLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "تأكيد أرشفة {title}" }) : t("catalog.archiveLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "أرشفة {title}" })}
                        className={`inline-flex min-h-9 shrink-0 items-center gap-1 whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-[12px] font-semibold transition-colors ${
                          confirming === row.id
                            ? "border-primary bg-[#fdf0d8] text-[#92600a]"
                            : "border-border bg-card text-muted-foreground hover:border-primary hover:text-primary"
                        }`}
                      >
                        <Archive className="h-3.5 w-3.5 shrink-0" />
                        {confirming === row.id ? t("catalog.confirm", "تأكيد؟") : t("catalog.archive", "أرشفة")}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <>
            <div className={`min-h-0 flex-1 overflow-auto scroll-slim transition-opacity ${refreshing ? "opacity-60" : ""}`}>
              <table className="w-full min-w-[900px] border-separate border-spacing-0">
                <thead>
                  <tr>
                    <th scope="col" className="sticky top-0 z-10 h-8 w-10 border-b border-border bg-card px-3 py-0 text-start shadow-[0_1px_0_hsl(var(--border))]">
                      <input
                        type="checkbox"
                        checked={rows.length > 0 && rows.every((r) => selected.has(r.id))}
                        onChange={(e) => setSelected(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())}
                        aria-label={t("catalog.selectAll", "تحديد الكل")}
                        className="h-[18px] w-[18px] cursor-pointer accent-[#0d5c52]"
                      />
                    </th>
                    <th className={TH}>{t("catalog.colProduct", "المنتج")}</th>
                    <th className={TH}>{t("catalog.category", "التصنيف")}</th>
                    <th className={TH}>{t("catalog.brand", "العلامة التجارية")}</th>
                    <th className={TH}>{t("catalog.colSeasonMaterial", "الموسم / الخامة")}</th>
                    <th className={TH}>{t("catalog.colVariants", "التركيبات")}</th>
                    <th className={TH}>{t("catalog.colPrice", "السعر")}</th>
                    <th className={TH}>{t("catalog.status", "الحالة")}</th>
                    <th className={`${TH} text-end`}>{t("catalog.colActions", "إجراءات")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id} className="hover:bg-[#f7fafa]">
                      <td className="h-[44px] border-b border-border px-3 py-1.5">
                        <input
                          type="checkbox"
                          checked={selected.has(row.id)}
                          onChange={(e) => toggleSelected(row.id, e.target.checked)}
                          aria-label={t("catalog.selectProduct", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "تحديد {title}" })}
                          className="h-[18px] w-[18px] cursor-pointer accent-[#0d5c52]"
                        />
                      </td>
                      <td className={TD}>
                        <div className="flex items-center gap-3">
                          {row.imageUrl ? (
                            <img src={row.imageUrl} alt="" loading="lazy" className="h-9 w-9 shrink-0 rounded-lg bg-muted object-cover object-center" />
                          ) : (
                            <span title={t("catalog.noImage", "لا توجد صورة")} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><ImageIcon className="h-4 w-4" /></span>
                          )}
                          <div className="min-w-0">
                            <p className="line-clamp-2 max-w-[340px] font-semibold leading-5 text-foreground" title={row.title || t("catalog.unnamed", "بلا اسم")}>{row.title || t("catalog.unnamed", "بلا اسم")}</p>
                            <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11px] leading-relaxed text-muted-foreground" title={row.skus.join("، ")}>
                              {row.skus[0] ? (
                                <>
                                  <span className="shrink-0 whitespace-nowrap">{t("catalog.variantSku", "كود تركيبة:")}</span>
                                  <bdi className="min-w-0 break-all font-mono">{row.skus[0]}</bdi>
                                </>
                              ) : t("catalog.noSku", "لا كود تركيبة بعد")}
                              {row.barcodes?.[0] && <span className="whitespace-nowrap">· <bdi>{row.barcodes[0]}</bdi></span>}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className={TD}>{categoryName.get(row.categoryId) ?? "—"}</td>
                      <td className={TD}>{brandName.get(row.brandId) ?? "—"}</td>
                      <td className={TD}>{[row.season, row.material].filter(Boolean).join(" / ") || "—"}</td>
                      <td className={`${TD} num`}>
                        {fmtInt(row.variantCount)}
                        {row.matchedOnly && (
                          <span className="ms-2 inline-block shrink-0 whitespace-nowrap rounded-full bg-[#fdf0d8] px-2 py-0.5 align-middle text-[10.5px] font-bold text-[#92600a]">
                            {t("catalog.matchedOnlyBadge", { n: fmtInt(row.variantCount), total: fmtInt(row.totalVariantCount), _fallback: "المطابق فقط: {n} من {total}" })}
                          </span>
                        )}
                      </td>
                      <td className={`${TD} num whitespace-nowrap`}>{priceRangeLabel(row, (n) => formatPriceValue(fmtNumber, n))}</td>
                      <td className={TD}>
                        <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-semibold ${(PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).tone}`}>
                          {t((PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).labelKey, (PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).label)}
                        </span>
                      </td>
                      <td className={TD}>
                        <div className="flex items-center justify-end gap-2">
                          <Link to={`/cashier/products/${row.id}/edit`} className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-semibold border-border text-foreground hover:border-primary hover:text-primary">
                            <Pencil className="h-3.5 w-3.5" /> {t("catalog.edit", "تعديل")}
                          </Link>
                          <button
                            type="button"
                            disabled={!canWrite || duplicate.isPending}
                            title={canWrite ? t("catalog.duplicate", "نسخ كمنتج جديد (أكواد جديدة، بلا كميات)") : writeTitle}
                            aria-label={t("catalog.duplicateLabel", { title: row.title || t("catalog.productFallback", "المنتج"), _fallback: "نسخ {title}" })}
                            onClick={() => duplicateRow(row)}
                            className="inline-flex items-center justify-center rounded-lg border border-border px-2 py-1.5 text-muted-foreground hover:border-primary hover:text-primary disabled:opacity-50"
                          >
                            <Copy className="h-3.5 w-3.5" />
                          </button>
                          {row.status === "archived" ? (
                            <button type="button" disabled={!canWrite} title={writeTitle} onClick={() => changeStatus(row, "active")} className="inline-flex items-center gap-1 rounded-lg border border-[#a9d8bc] bg-[#e2f3e8] px-2.5 py-1.5 text-[12px] font-semibold text-[#177245] hover:border-[#177245]">
                              <RotateCcw className="h-3.5 w-3.5" /> {confirming === row.id ? t("catalog.confirmRestore", "تأكيد الرجوع؟") : t("catalog.restore", "إعادته إلى البيع")}
                            </button>
                          ) : (
                            <button type="button" disabled={!canWrite} title={writeTitle} onClick={() => changeStatus(row, "archived")} className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-semibold ${confirming === row.id ? "border-primary bg-[#fdf0d8] text-[#92600a]" : "border-border text-muted-foreground hover:border-primary hover:text-primary"}`}>
                              <Archive className="h-3.5 w-3.5 shrink-0" /> {confirming === row.id ? t("catalog.confirmArchive", "تأكيد الأرشفة؟") : t("catalog.archive", "أرشفة")}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {rows.length === 0 && (
              <div className="flex shrink-0 flex-wrap items-center justify-center gap-3 border-t border-border px-2.5 py-1.5 text-center">
                <p className="text-[13px] text-muted-foreground">
                  {isFiltered
                    ? t("catalog.emptyFiltered", "لا يوجد منتج مطابق للبحث والفلاتر")
                    : t("catalog.empty", "لا توجد منتجات معروضة للبيع بعد")}
                </p>
                <Link to={addHref} data-testid="catalog-add-product-empty" className={PRIMARY}><Plus className="h-4 w-4" /> {t("products.add", "إضافة منتج")}</Link>
                {isFiltered ? (
                  <button type="button" className={GHOST} onClick={clearFilters}>
                    {t("catalog.clearFilters", "مسح البحث والتصفيات")}
                  </button>
                ) : (
                  <>
                    <button type="button" className={GHOST} onClick={() => patch({ status: "" })}>
                      {t("catalog.showAllStatuses", "اعرض كل الحالات")}
                    </button>
                    <Link to="/cashier/inventory/import" className={GHOST}><Upload className="h-4 w-4" /> {t("catalog.importExcel", "استيراد من ملف Excel")}</Link>
                  </>
                )}
              </div>
            )}
            </>
          )}
          {total > 0 && (
            <div className="flex shrink-0 flex-wrap items-center gap-3 px-4 py-2 border-t border-border bg-card">
              <p className="text-[12px] text-muted-foreground">
                {t("catalog.rangeOf", { from: fmtInt(from), to: fmtInt(to), total: fmtInt(total), _fallback: `${fmtInt(from)}–${fmtInt(to)} من ${arabicCount(total, { zero: "لا منتجات", one: "منتج واحد", two: "منتجان", few: "منتجات", many: "منتجًا" })}` })}
              </p>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => goPage(Math.max(0, page - 1))}
                  disabled={page === 0}
                  className={`${GHOST} disabled:cursor-not-allowed disabled:opacity-40`}
                >
                  {t("catalog.prev", "السابق")}
                </button>
                <span className="text-[12px] font-semibold text-muted-foreground">
                  {t("catalog.pageOf", { page: fmtInt(page + 1), pages: fmtInt(pages), _fallback: `صفحة ${fmtInt(page + 1)} من ${fmtInt(pages)}` })}
                </span>
                <button
                  type="button"
                  onClick={() => goPage(page + 1)}
                  disabled={!products.data?.hasMore}
                  className={`${GHOST} disabled:cursor-not-allowed disabled:opacity-40`}
                >
                  {t("catalog.next", "التالي")}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
      {dialog === "bulkPrice" && (
        <BulkPriceDialog
          t={t}
          count={selected.size}
          pending={bulkUpdate.isPending}
          onClose={() => setDialog(null)}
          onPreview={(operation, value) =>
            catalogApi.bulkPricePreview({ productIds: selectedIds, operation, value })
          }
          onApply={(operation, value) =>
            runBulk({ action: "price", operation, value }, (out) =>
              t("catalog.toastBulkPrice", {
                n: fmtInt(out.product_count),
                _fallback: "طُبّق تعديل السعر على {n} منتجًا وسُجّل في سجل العمليات",
              }),
            )
          }
        />
      )}
      {dialog === "bulkCategory" && (
        <BulkPickDialog
          t={t}
          title={t("catalog.bulkCategoryTitle", "نقل المحدد لتصنيف")}
          count={selected.size}
          pending={bulkUpdate.isPending}
          options={(categories.data ?? []).map((c) => ({ value: String(c.id), label: c.name }))}
          noneLabel={t("catalog.noCategory", "بدون تصنيف")}
          onClose={() => setDialog(null)}
          onApply={(categoryId) =>
            runBulk({ action: "category", categoryId }, (out) =>
              t("catalog.toastBulkCategory", { n: fmtInt(out.product_count), _fallback: "نُقل {n} منتجًا للتصنيف الجديد" }),
            )
          }
        />
      )}
      {dialog === "bulkSeason" && (
        <BulkPickDialog
          t={t}
          title={t("catalog.bulkSeasonTitle", "تغيير موسم المحدد")}
          count={selected.size}
          pending={bulkUpdate.isPending}
          options={(seasons.data ?? []).map((name) => ({ value: name, label: name }))}
          noneLabel={t("catalog.noSeason", "بدون موسم")}
          allowNew
          newLabel={t("catalog.newSeason", "موسم جديد")}
          onClose={() => setDialog(null)}
          onApply={(season) =>
            runBulk({ action: "season", season: season || null }, (out) =>
              t("catalog.toastBulkSeason", { n: fmtInt(out.product_count), _fallback: "غُيّر موسم {n} منتجًا" }),
            )
          }
        />
      )}
      {dialog === "export" && (
        <ExportDialog
          t={t}
          total={total}
          onClose={() => setDialog(null)}
          onExport={async ({ format, scope }) => {
            const file = await catalogApi.exportProducts({
              format,
              scope,
              term: typed,
              status: filters.status,
              categoryId: filters.categoryId,
              brandId: filters.brandId,
              season: filters.season,
            });
            const blob = new Blob([file.text], { type: file.type });
            const href = URL.createObjectURL(blob);
            if (format === "price_list") {
              const opened = window.open(href, "_blank");
              if (!opened) {
                const a = document.createElement("a");
                a.href = href;
                a.download = file.filename;
                a.click();
              }
            } else {
              const a = document.createElement("a");
              a.href = href;
              a.download = file.filename;
              document.body.appendChild(a);
              a.click();
              a.remove();
            }
            window.setTimeout(() => URL.revokeObjectURL(href), 4000);
            toast.success(t("catalog.toastExported", "نُزّل ملف التصدير وسُجّل في سجل العمليات"));
            setDialog(null);
          }}
        />
      )}
      {dialog === "taxonomy" && (
        <TaxonomyDialog
          t={t}
          query={taxonomy}
          mutation={taxonomyMutation}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  );
}

function DialogShell({ t, title, basis, onClose, children, wide = false }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="presentation">
      <button
        type="button"
        aria-label={t("catalog.close", "إغلاق")}
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-[rgba(23,36,43,.44)]"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`relative max-h-[calc(100dvh-48px)] w-full overflow-y-auto rounded-xl bg-white p-5 shadow-[0_0_40px_rgba(20,35,40,.18)] ${wide ? "max-w-[640px]" : "max-w-[560px]"}`}
      >
        <h2 className="text-[16px] font-bold leading-6">{title}</h2>
        {basis && <p className="mb-4 mt-1 text-[12px] leading-[18px] text-muted-foreground">{basis}</p>}
        {children}
      </div>
    </div>
  );
}

const DIALOG_ACTIONS = "mt-5 flex gap-2";
const NOTE = "mt-4 rounded-lg border border-border bg-[#eef4f3] p-3 text-[12px] leading-[18px]";

function BulkPriceDialog({ t, count, pending, onClose, onPreview, onApply }) {
  const [operation, setOperation] = useState("percent");
  const [value, setValue] = useState("10");
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState("");
  useEffect(() => {
    let live = true;
    const id = window.setTimeout(() => {
      onPreview(operation, operation === "round" ? null : value)
        .then((out) => {
          if (live) {
            setPreview(out);
            setPreviewError("");
          }
        })
        .catch((e) => {
          if (live) {
            setPreview(null);
            setPreviewError(e?.message ?? "");
          }
        });
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(id);
    };
    // onPreview is rebuilt per render; operation/value are the real inputs.
  }, [operation, value]);
  const sample = Array.isArray(preview?.products) ? preview.products.find((p) => p.before_min != null) : null;
  return (
    <DialogShell
      t={t}
      title={t("catalog.bulkPriceTitle", "تعديل أسعار المحدد")}
      basis={t("catalog.bulkPriceBasis", {
        n: fmtInt(count),
        _fallback: "سيُعدَّل سعر {n} منتجًا. المعاينة قبل التطبيق، والتغيير يُسجَّل قبل/بعد.",
      })}
      onClose={onClose}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-[12px] font-semibold text-muted-foreground">
          {t("catalog.bulkOperation", "العملية")}
          <select value={operation} onChange={(e) => setOperation(e.target.value)} className={FIELD}>
            <option value="percent">{t("catalog.bulkPercent", "زيادة / تخفيض بنسبة %")}</option>
            <option value="fixed">{t("catalog.bulkFixed", "تعيين سعر موحّد")}</option>
            <option value="round">{t("catalog.bulkRound", "تقريب الأسعار لأقرب ٥")}</option>
          </select>
        </label>
        <label className="grid gap-1 text-[12px] font-semibold text-muted-foreground">
          {t("catalog.bulkValue", "القيمة")}
          <input
            value={value}
            disabled={operation === "round"}
            onChange={(e) => setValue(e.target.value)}
            inputMode="decimal"
            dir="ltr"
            className={`${FIELD} text-start tabular-nums disabled:opacity-50`}
          />
        </label>
      </div>
      <p className={NOTE} role="status">
        {previewError
          ? previewError
          : sample
            ? t("catalog.bulkPreviewSample", {
                title: sample.title,
                before: formatPriceValue(fmtNumber, sample.before_min),
                after: formatPriceValue(fmtNumber, sample.after_min),
                changed: fmtInt(preview.changed_variants),
                variants: fmtInt(preview.variant_count),
                _fallback:
                  "مثال: «{title}» {before} ← {after} ج.م · ستتغير {changed} من {variants} تركيبة.",
              })
            : t("catalog.bulkPreviewLoading", "جارٍ حساب المعاينة…")}
      </p>
      <div className={DIALOG_ACTIONS}>
        <button
          type="button"
          disabled={pending || Boolean(previewError) || !preview}
          onClick={() => onApply(operation, operation === "round" ? null : value)}
          className={`${PRIMARY} disabled:opacity-50`}
        >
          {t("catalog.bulkApply", "تطبيق على المحدد")}
        </button>
        <button type="button" onClick={onClose} className={GHOST}>
          {t("catalog.cancel", "إلغاء")}
        </button>
      </div>
    </DialogShell>
  );
}

function BulkPickDialog({ t, title, count, pending, options, noneLabel, allowNew, newLabel, onClose, onApply }) {
  const [value, setValue] = useState("");
  const [fresh, setFresh] = useState("");
  return (
    <DialogShell
      t={t}
      title={title}
      basis={t("catalog.bulkPickBasis", { n: fmtInt(count), _fallback: "سيشمل {n} منتجًا محددًا، ويُسجَّل في سجل العمليات." })}
      onClose={onClose}
    >
      <div className="grid gap-3">
        <select value={value} onChange={(e) => setValue(e.target.value)} className={FIELD} aria-label={title}>
          <option value="">{noneLabel}</option>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
          {allowNew && <option value="__new">{newLabel}</option>}
        </select>
        {allowNew && value === "__new" && (
          <input
            value={fresh}
            onChange={(e) => setFresh(e.target.value)}
            placeholder={newLabel}
            aria-label={newLabel}
            className={FIELD}
          />
        )}
      </div>
      <div className={DIALOG_ACTIONS}>
        <button
          type="button"
          disabled={pending || (value === "__new" && !fresh.trim())}
          onClick={() => onApply(value === "__new" ? fresh.trim() : value)}
          className={`${PRIMARY} disabled:opacity-50`}
        >
          {t("catalog.bulkApply", "تطبيق على المحدد")}
        </button>
        <button type="button" onClick={onClose} className={GHOST}>
          {t("catalog.cancel", "إلغاء")}
        </button>
      </div>
    </DialogShell>
  );
}

function ExportDialog({ t, total, onClose, onExport }) {
  const [format, setFormat] = useState("csv");
  const [scope, setScope] = useState("product");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <DialogShell
      t={t}
      title={t("catalog.exportTitle", "تصدير المنتجات")}
      basis={t("catalog.exportBasis", {
        n: fmtInt(total),
        _fallback: "سيُصدَّر {n} منتجًا مطابقًا للبحث والفلاتر الظاهرة.",
      })}
      onClose={onClose}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 text-[12px] font-semibold text-muted-foreground">
          {t("catalog.exportFormat", "الصيغة")}
          <select value={format} onChange={(e) => setFormat(e.target.value)} className={FIELD}>
            <option value="csv">{t("catalog.exportCsv", "CSV — Excel")}</option>
            <option value="price_list">{t("catalog.exportPriceList", "قائمة أسعار للطباعة")}</option>
          </select>
        </label>
        <label className="grid gap-1 text-[12px] font-semibold text-muted-foreground">
          {t("catalog.exportScope", "المحتوى")}
          <select value={scope} onChange={(e) => setScope(e.target.value)} className={FIELD}>
            <option value="product">{t("catalog.exportPerProduct", "منتج لكل صف")}</option>
            <option value="variant">{t("catalog.exportPerVariant", "تركيبة لكل صف (SKU وباركود)")}</option>
          </select>
        </label>
      </div>
      <p className={NOTE}>
        {t(
          "catalog.exportNote",
          "التصدير يطابق البحث والفلاتر الظاهرة، ويُسجَّل في سجل العمليات باسم من صدّره. لا كميات في الملف — الكميات من المخزون.",
        )}
      </p>
      {error && (
        <p role="alert" className="mt-3 text-[13px] font-semibold text-[#b3261e]">
          {error}
        </p>
      )}
      <div className={DIALOG_ACTIONS}>
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              await onExport({ format, scope });
            } catch (e) {
              setError(e?.message ?? t("catalog.exportError", "تعذّر التصدير"));
            } finally {
              setBusy(false);
            }
          }}
          className={`${PRIMARY} disabled:opacity-50`}
        >
          {format === "price_list" ? t("catalog.exportPrint", "فتح قائمة الأسعار") : t("catalog.exportDownload", "تنزيل الملف")}
        </button>
        <button type="button" onClick={onClose} className={GHOST}>
          {t("catalog.cancel", "إلغاء")}
        </button>
      </div>
    </DialogShell>
  );
}

function TaxonomyDialog({ t, query, mutation, onClose }) {
  const [editing, setEditing] = useState(null); // {kind,id,name}
  const [merging, setMerging] = useState(null); // {kind,id,name}
  const [mergeTarget, setMergeTarget] = useState("");
  const data = query.data ?? { categories: [], brands: [], seasons: [] };
  const groups = [
    ["category", t("catalog.category", "التصنيف"), data.categories],
    ["brand", t("catalog.brand", "العلامة التجارية"), data.brands],
    ["season", t("catalog.season", "الموسم"), data.seasons],
  ];
  async function run(input, success) {
    try {
      await mutation.mutateAsync(input);
      toast.success(success);
      setEditing(null);
      setMerging(null);
      query.refetch();
    } catch (e) {
      toast.error(e?.message ?? t("catalog.taxonomyError", "تعذّر تنفيذ العملية"));
    }
  }
  return (
    <DialogShell
      t={t}
      wide
      title={t("catalog.taxonomyTitle", "التصنيفات والعلامات والمواسم")}
      basis={t("catalog.taxonomyBasis", "إعادة تسمية أو دمج أو حذف — الحذف ممنوع إن كان مستخدمًا في منتجات.")}
      onClose={onClose}
    >
      {query.isLoading ? (
        <p role="status" className="text-[13px] text-muted-foreground">
          {t("catalog.filterLoading", "جارٍ التحميل…")}
        </p>
      ) : query.isError ? (
        <div role="alert" className="flex items-center gap-3 text-[13px] font-semibold text-[#b3261e]">
          {t("catalog.taxonomyLoadError", "تعذّر تحميل التصنيفات والعلامات.")}
          <button type="button" onClick={() => query.refetch()} className={GHOST}>
            {t("catalog.retry", "حاول مرة أخرى")}
          </button>
        </div>
      ) : (
        <div className="grid gap-4">
          {groups.map(([kind, label, rows]) => (
            <section key={kind} aria-label={label}>
              <h3 className="mb-1 text-[12px] font-bold text-muted-foreground">{label}</h3>
              {rows.length === 0 && (
                <p className="py-1 text-[13px] text-muted-foreground">{t("catalog.taxonomyEmpty", "لا شيء بعد")}</p>
              )}
              {rows.map((row) => (
                <div key={`${kind}-${row.id ?? row.name}`} className="flex flex-wrap items-center gap-2 border-b border-border py-2">
                  <span className="min-w-0 flex-1 truncate text-[14px]" title={row.name}>
                    {row.name}
                    <span className="ms-2 text-[12px] text-muted-foreground tabular-nums">
                      {t("catalog.taxonomyCount", { n: fmtInt(row.products), _fallback: "· {n} منتجًا" })}
                    </span>
                  </span>
                  {editing?.kind === kind && editing.id === row.id ? (
                    <>
                      <input
                        value={editing.name}
                        onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                        aria-label={t("catalog.rename", "إعادة تسمية")}
                        className={`${FIELD} w-44`}
                      />
                      <button
                        type="button"
                        disabled={mutation.isPending || !editing.name.trim()}
                        onClick={() =>
                          run(
                            { op: "rename", kind, id: row.id, name: editing.name.trim() },
                            t("catalog.toastRenamed", "أُعيدت التسمية وانعكست على كل المنتجات"),
                          )
                        }
                        className={`${PRIMARY} h-8 px-3 text-[12px] disabled:opacity-50`}
                      >
                        {t("catalog.save", "حفظ")}
                      </button>
                      <button type="button" onClick={() => setEditing(null)} className={`${GHOST} h-8 px-3 text-[12px]`}>
                        {t("catalog.cancel", "إلغاء")}
                      </button>
                    </>
                  ) : merging?.kind === kind && merging.id === (row.id ?? row.name) ? (
                    <>
                      <select
                        value={mergeTarget}
                        onChange={(e) => setMergeTarget(e.target.value)}
                        aria-label={t("catalog.mergeInto", "دمج في")}
                        className={`${FIELD} w-44`}
                      >
                        <option value="">{t("catalog.mergeInto", "دمج في…")}</option>
                        {rows
                          .filter((other) => other.id && other.id !== row.id)
                          .map((other) => (
                            <option key={other.id} value={other.id}>
                              {other.name}
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        disabled={mutation.isPending || !mergeTarget}
                        onClick={() =>
                          run(
                            merging.loose
                              ? { op: "mergeLooseSeason", kind, name: row.name, targetId: mergeTarget }
                              : { op: "merge", kind, id: row.id, targetId: mergeTarget },
                            t("catalog.toastMerged", "دُمج ونُقلت المنتجات للهدف"),
                          )
                        }
                        className={`${PRIMARY} h-8 px-3 text-[12px] disabled:opacity-50`}
                      >
                        {t("catalog.merge", "دمج")}
                      </button>
                      <button type="button" onClick={() => setMerging(null)} className={`${GHOST} h-8 px-3 text-[12px]`}>
                        {t("catalog.cancel", "إلغاء")}
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        disabled={!row.id}
                        title={!row.id ? t("catalog.taxonomyLoose", "موسم مكتوب على المنتجات فقط — ادمجه من منتجاته أو عرّفه أولًا") : undefined}
                        onClick={() => setEditing({ kind, id: row.id, name: row.name })}
                        className={`${GHOST} h-8 px-3 text-[12px] disabled:opacity-50`}
                      >
                        {t("catalog.rename", "إعادة تسمية")}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setMerging({ kind, id: row.id ?? row.name, name: row.name, loose: !row.id });
                          setMergeTarget("");
                        }}
                        className={`${GHOST} h-8 px-3 text-[12px] disabled:opacity-50`}
                      >
                        {t("catalog.merge", "دمج")}
                      </button>
                      <button
                        type="button"
                        disabled={!row.id || row.products > 0 || mutation.isPending}
                        title={
                          row.products > 0
                            ? t("catalog.deleteUsed", "مستخدم في منتجات — انقلها أو ادمجه أولًا")
                            : undefined
                        }
                        onClick={() =>
                          run({ op: "delete", kind, id: row.id }, t("catalog.toastTaxonomyDeleted", "حُذف"))
                        }
                        className="inline-flex h-8 items-center rounded-lg border border-border bg-card px-3 text-[12px] font-semibold text-[#b3261e] disabled:opacity-50"
                      >
                        {t("catalog.delete", "حذف")}
                      </button>
                    </>
                  )}
                </div>
              ))}
            </section>
          ))}
        </div>
      )}
      <div className={DIALOG_ACTIONS}>
        <button type="button" onClick={onClose} className={GHOST}>
          {t("catalog.close", "إغلاق")}
        </button>
      </div>
    </DialogShell>
  );
}
