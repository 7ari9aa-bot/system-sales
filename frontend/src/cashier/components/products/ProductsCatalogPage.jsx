import { Link, useSearchParams } from "react-router-dom";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Image as ImageIcon,
  Layers,
  Loader2,
  LayoutGrid,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  X,
  TableProperties,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { useBrands, useCategories } from "@/cashier/api/useCatalogWrite";
import { PAGE_SIZE, useCatalogPage, useSetProductStatus } from "@/cashier/api/useCatalogList";
import { useStockSeasons } from "@/cashier/api/useStock";
import { PRODUCT_STATUS, priceRangeLabel } from "@/cashier/lib/productRows";
import { useIsMobile } from "@/hooks/use-mobile";
import { newProductHref } from "@/products/intake/intakeDraft";
import { arabicCount, fmtInt, fmtNumber } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { PRODUCTS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/9f08bfb9b_generated_f96caf77.jpg";


// صفحة المنتجات: سجل الكتالوج. المخزون له شاشته (أرصدة وحركات)، وهنا الموديلات نفسها:
// تبحث، تفلتر، تفتح للتعديل، تأرشف، أو ترجّع للبيع. عرض كروت مع مكان مخصص للصورة وعرض جدول بديل.

const PRIMARY =
  "inline-flex h-11 items-center gap-3 rounded-xl border px-5 text-[14px] font-bold transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0d5c52] border-[#17242b] bg-[#17242b] text-white! hover:bg-[#24333d] hover:border-[#24333d]";
const GHOST =
  "inline-flex h-11 items-center gap-3 rounded-xl border px-4 text-[14px] font-semibold transition-colors border-border bg-card text-foreground hover:border-primary hover:text-primary";
const FIELD =
  "h-11 min-w-0 rounded-xl border px-3 text-[14px] transition-[border-color,box-shadow] focus:shadow-[0_0_0_3px_rgba(13,92,82,.15)] border-border bg-card text-foreground outline-none focus:border-primary";
const SELECT = `${FIELD} min-w-[150px] flex-1 basis-[160px] truncate appearance-none pe-9 bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2216%22 height=%2216%22 viewBox=%220 0 24 24%22 fill=%22none%22 stroke=%22%23666%22 stroke-width=%222%22><path d=%22m6 9 6 6 6-6%22/></svg>')] bg-[position:left_0.75rem_center] bg-no-repeat`;
const TH = "h-8 px-2.5 py-0 text-[12px] font-semibold text-start text-muted-foreground";
const TD = "h-[34px] px-2.5 py-0 text-[13px] align-middle text-start text-foreground";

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
  };

  const clearFilters = () => {
    setTyped("");
    setFilters(DEFAULT_FILTERS);
    setPage(0);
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
      className="-m-4 flex min-h-0 flex-col bg-white text-foreground [--products-shell-offset:48px] [--background:0_0%_100%] [--foreground:215_25%_13%] [--card:0_0%_100%] [--card-foreground:215_25%_13%] [--muted:210_14%_96%] [--muted-foreground:210_9%_40%] [--border:210_14%_88%] [--primary:174_62%_26%] sm:-m-6 lg:-m-8 lg:[--products-shell-offset:0px]"
    >
      <div className="flex min-h-0 w-full flex-1 flex-col gap-3 px-4 py-4 sm:px-6 lg:p-7">
        <header className="flex shrink-0 flex-wrap items-center gap-4">
          <img
            src={HERO_IMAGE}
            alt="رف ملابس في المحل"
            loading="eager"
            fetchPriority="high"
            decoding="async"
            className="hidden h-[72px] w-[112px] shrink-0 rounded-xl border border-border object-cover object-center sm:block"
          />
          <div className="min-w-0 flex-1">
            <h1 className="font-heading text-[20px] font-bold leading-snug text-foreground">{t("products.title", "المنتجات")}</h1>
            <p className="mt-1 line-clamp-2 max-w-[620px] text-[13px] leading-relaxed text-muted-foreground">
              {countsPending ? t("catalog.loading", "جارٍ تحميل المنتجات…") : t("catalog.summary", { total: fmtInt(total), from: fmtInt(from), to: fmtInt(to), page: fmtInt(page + 1), pages: fmtInt(pages), _fallback: `${arabicCount(total, { zero: "لا منتجات", one: "منتج واحد", two: "منتجان", few: "منتجات", many: "منتجًا" })} · يُعرض ${fmtInt(from)}–${fmtInt(to)}` })}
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
            <Link
              to="/cashier/inventory/import"
              className={`${GHOST} ${canWrite ? "" : "pointer-events-none opacity-50"}`}
              aria-disabled={!canWrite}
              title={writeTitle}
            >
              <Upload className="h-4 w-4" /> {t("catalog.importExcel", "استيراد من ملف Excel")}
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

        <div className="shrink-0 rounded-[18px] border p-3 shadow-[0_1px_2px_rgba(23,36,43,.05)] border-border bg-card">
          <div className="flex flex-wrap items-center gap-3">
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
              <option value="name_desc">{t("catalog.sortNameDesc", "الاسم (ي – أ)")}</option>
            </select>
          </div>
        </div>

        <div aria-busy={refreshing || pagePending} className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[18px] border border-border bg-card shadow-[0_1px_2px_rgba(23,36,43,.05)]">
          {refreshing && (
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
            <div className="scrollbar-thin grid min-h-0 flex-1 auto-rows-max content-start grid-cols-2 gap-3 overflow-y-auto p-4 lg:grid-cols-4 xl:grid-cols-5" role="status" aria-label={t("catalog.loading", "جارٍ تحميل المنتجات…")}>
              {Array.from({ length: 10 }).map((_, i) => (
                <div key={i} aria-hidden="true" className="overflow-hidden rounded-2xl border border-border">
                  <div className="aspect-[4/3] animate-pulse bg-muted" />
                  <div className="space-y-2 p-4"><div className="h-4 w-3/4 animate-pulse rounded bg-muted" /><div className="h-3 w-1/2 animate-pulse rounded bg-muted" /></div>
                </div>
              ))}
            </div>
          ) : rows.length === 0 && viewMode !== "table" ? (
            <div className="flex min-h-0 flex-1 flex-col justify-between gap-5 overflow-y-auto p-4 text-center sm:p-6">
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
                    <ol className="grid w-full flex-1 gap-3 text-start sm:grid-cols-2 xl:grid-cols-4">
                      {[
                        ["عرّف الموديل", "الاسم والتصنيف والعلامة وسعر البيع."],
                        ["المقاسات والألوان", "كل تركيبة لها كودها وسعرها."],
                        ["الكميات من المشتريات", "إدخال البضاعة وعدد القطع في صفحة المشتريات فقط."],
                        ["اطبع الباركود وبِع", "ملصقات لكل تركيبة، ثم البيع من الكاشير."],
                      ].map(([title, body], i) => (
                        <li key={title} className="flex min-h-[120px] flex-col justify-between rounded-2xl border border-border bg-card px-4 py-3">
                          <span>
                            <span className="grid h-7 w-7 place-items-center rounded-full bg-primary/10 text-[12px] font-bold text-primary tabular-nums">{i + 1}</span>
                            <p className="mt-2 text-[14px] font-semibold leading-5">{title}</p>
                          </span>
                          <p className="mt-2 text-[12px] leading-[18px] text-muted-foreground">{body}</p>
                        </li>
                      ))}
                    </ol>
                  </>
                );
              })()}
            </div>
          ) : viewMode === "cards" ? (
            /* عرض البطاقات مع مساحة بارزة للصورة */
            <div className={`scrollbar-thin grid min-h-0 flex-1 auto-rows-[304px] content-start grid-cols-2 gap-3 overflow-y-auto p-4 transition-opacity lg:grid-cols-4 xl:grid-cols-5 ${refreshing ? "opacity-60" : ""}`}>
              {rows.map((row, index) => (
                <div
                  key={row.id}
                  className="group relative flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-[0_1px_3px_rgba(23,36,43,.05)] transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-[0_10px_24px_-8px_rgba(23,36,43,.12)]"> {/* مكان الصورة المخصص للمنتج */} <Link to={`/cashier/products/${row.id}/edit`} className="relative block h-[124px] w-full shrink-0 overflow-hidden border-b border-border bg-[#f1f4f5]"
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

                  {/* تفاصيل الموديل الأساسية */}
                  <div className="flex flex-1 flex-col justify-between p-4">
                    <div>
                      <Link
                        to={`/cashier/products/${row.id}/edit`}
                        className="line-clamp-1 font-heading text-[15px] font-bold text-foreground transition-colors hover:text-primary"
                        title={row.title || t("catalog.unnamed", "بلا اسم")}
                      >
                        {row.title || t("catalog.unnamed", "بلا اسم")}
                      </Link>

                      <div className="mt-1.5 flex flex-col gap-0.5 text-[12px] text-muted-foreground">
                        <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 font-medium" title={row.skus.join("، ")}>
                          {row.skus[0] ? (
                            <>
                              <span className="shrink-0 whitespace-nowrap">{t("catalog.variantSku", "كود تركيبة:")}</span>
                              <bdi className="min-w-0 break-all font-mono">{row.skus[0]}</bdi>
                              {row.skus.length > 1 && (
                                <span className="shrink-0 whitespace-nowrap rounded-full bg-muted px-1.5 py-px text-[10.5px] font-bold">
                                  {t("catalog.moreSkus", { n: fmtInt(row.skus.length - 1), _fallback: "+{n} كود تركيبة آخر" })}
                                </span>
                              )}
                            </>
                          ) : t("catalog.noSku", "لا كود تركيبة بعد")}
                        </span>
                        {row.barcodes?.[0] && (
                          <span className="num block break-all text-[11px]" title={row.barcodes[0]}><bdi>{row.barcodes[0]}</bdi></span>
                        )}
                        {[categoryName.get(row.categoryId), brandName.get(row.brandId), [row.season, row.material].filter(Boolean).join(" / ")].filter(Boolean).length > 0 && (
                          <span className="truncate" title={[categoryName.get(row.categoryId), brandName.get(row.brandId), [row.season, row.material].filter(Boolean).join(" / ")].filter(Boolean).join(" · ")}>
                            {[categoryName.get(row.categoryId), brandName.get(row.brandId), [row.season, row.material].filter(Boolean).join(" / ")].filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </div>
                    </div>

<div className="mt-4 flex flex-wrap items-baseline justify-between gap-3 border-t border-border pt-3">
                      <div className="flex items-baseline gap-1.5">
                        <span className="whitespace-nowrap text-[11px] font-medium text-muted-foreground">{t("catalog.priceLabel", "السعر:")}</span>
                        <span className="font-heading whitespace-nowrap text-[15px] font-bold text-foreground">
                          {priceRangeLabel(row, (n) => fmtNumber(n, 2))}
                        </span>
                      </div>
                      <span className="inline-flex flex-wrap items-center gap-x-1.5 gap-y-1 rounded-md border border-border bg-card px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">
                        <Layers className="h-3 w-3 text-muted-foreground" />
                        {row.matchedOnly && (
                          <span className="shrink-0 whitespace-nowrap rounded-full bg-[#fdf0d8] px-2 py-0.5 text-[10.5px] font-bold text-[#92600a]">
                            {t("catalog.matchedOnlyBadge", { n: fmtInt(row.variantCount), total: fmtInt(row.totalVariantCount), _fallback: "المطابق فقط: {n} من {total}" })}
                          </span>
                        )}
                        <span className="whitespace-nowrap">{arabicCount(row.variantCount, { zero: "لا تركيبات", one: "تركيبة واحدة", two: "تركيبتان", few: "تركيبات", many: "تركيبة" })}</span>
                      </span>
                    </div>
                  </div>

                  {/* الإجراءات السريعة */}
                  <div className="flex items-center gap-3 border-border px-3.5 py-2.5 border-t bg-card">
                    <Link
                      to={`/cashier/products/${row.id}/edit`}
                      className="inline-flex min-h-9 flex-1 items-center justify-center gap-3 rounded-lg border py-1.5 text-[12px] font-semibold transition-colors border-border bg-card text-foreground hover:border-primary hover:text-primary"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      {t("catalog.edit", "تعديل")}
                    </Link>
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
              <table className="w-full min-w-[900px] border-collapse">
                <thead className="sticky top-0 z-10 border-b border-border bg-card">
                  <tr>
                    <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center text-[12px] font-semibold text-muted-foreground">{t("cashier.returns.colIndex", "م")}</th>
                    <th className={TH}>{t("catalog.colProduct", "المنتج")}</th>
                    <th className={TH}>{t("catalog.category", "التصنيف")}</th>
                    <th className={TH}>{t("catalog.brand", "العلامة التجارية")}</th>
                    <th className={TH}>{t("catalog.colSeasonMaterial", "الموسم / الخامة")}</th>
                    <th className={TH}>{t("catalog.colVariants", "التركيبات")}</th>
                    <th className={TH}>{t("catalog.colPrice", "السعر")}</th>
                    <th className={TH}>{t("catalog.status", "الحالة")}</th>
                    <th className={TH}>{t("catalog.colActions", "إجراءات")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, index) => (
                    <tr key={row.id} className="border-b border-border hover:bg-[#f7fafa]">
                      <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{from + index}</td>
                      <td className={TD}>
                        <div className="flex items-center gap-3">
                          {row.imageUrl ? (
                            <img src={row.imageUrl} alt="" loading="lazy" className="h-8 w-8 shrink-0 rounded-md bg-muted object-cover object-center" />
                          ) : (
                            <span title={t("catalog.noImage", "لا توجد صورة")} className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground"><ImageIcon className="h-4 w-4" /></span>
                          )}
                          <div className="min-w-0">
                            <p className="truncate font-semibold text-foreground">{row.title || t("catalog.unnamed", "بلا اسم")}</p>
                            <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11px] leading-relaxed text-muted-foreground" title={row.skus.join("، ")}>
                              {row.skus[0] ? (
                                <>
                                  <span className="shrink-0 whitespace-nowrap">{t("catalog.variantSku", "كود تركيبة:")}</span>
                                  <bdi className="min-w-0 break-all font-mono">{row.skus[0]}</bdi>
                                  {row.skus.length > 1 && (
                                    <span className="shrink-0 whitespace-nowrap rounded-full bg-muted px-1.5 py-px font-bold">
                                      {t("catalog.moreSkus", { n: fmtInt(row.skus.length - 1), _fallback: "+{n} كود تركيبة آخر" })}
                                    </span>
                                  )}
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
                      <td className={`${TD} num whitespace-nowrap`}>{priceRangeLabel(row, (n) => fmtNumber(n, 2))}</td>
                      <td className={TD}>
                        <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-semibold ${(PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).tone}`}>
                          {t((PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).labelKey, (PRODUCT_STATUS[row.status] ?? PRODUCT_STATUS.draft).label)}
                        </span>
                      </td>
                      <td className={TD}>
                        <div className="flex items-center gap-3">
                          <Link to={`/cashier/products/${row.id}/edit`} className="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[12px] font-semibold border-border text-foreground hover:border-primary hover:text-primary">
                            <Pencil className="h-3.5 w-3.5" /> {t("catalog.edit", "تعديل")}
                          </Link>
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
          {rows.length > 0 && rows.length <= 5 && (
            <section aria-label="شغل الكتالوج" className="grid shrink-0 gap-3 border-t border-border bg-card p-4 sm:grid-cols-2 xl:grid-cols-4">
              {[
                { value: fmtInt(rows.filter((row) => !row.imageUrl).length), label: "منتج بلا صورة في هذه الصفحة", href: null },
                { value: fmtInt(rows.reduce((sum, row) => sum + (row.variantCount || 0), 0)), label: "تركيبة مقاس ولون في هذه الصفحة", href: null },
                { value: "المشتريات", label: "إدخال الكميات والتوريد من هناك", href: "/cashier/purchases" },
                { value: "الباركود", label: "اطبع ملصقات التركيبات الجاهزة", href: "/cashier/labels" },
              ].map((card) => {
                const inner = (
                  <>
                    <span className="block text-[20px] font-bold leading-7 tabular-nums">{card.value}</span>
                    <span className="mt-1 block text-[12px] leading-[18px] text-muted-foreground">{card.label}</span>
                  </>
                );
                return card.href ? (
                  <Link key={card.label} to={card.href} className="rounded-2xl border border-border bg-card px-4 py-3 transition-colors hover:border-primary/40">{inner}</Link>
                ) : (
                  <div key={card.label} className="rounded-2xl border border-border bg-card px-4 py-3">{inner}</div>
                );
              })}
            </section>
          )}
          {total > 0 && (
            <div className="flex shrink-0 flex-wrap items-center justify-center gap-x-8 gap-y-2 px-4 py-3 border-t border-border bg-card">
              <p className="text-[12px] text-muted-foreground">
                {t("catalog.rangeOf", { from: fmtInt(from), to: fmtInt(to), total: fmtInt(total), _fallback: `${fmtInt(from)}–${fmtInt(to)} من ${arabicCount(total, { zero: "لا منتجات", one: "منتج واحد", two: "منتجان", few: "منتجات", many: "منتجًا" })}` })}
              </p>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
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
                  onClick={() => setPage((p) => p + 1)}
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
    </div>
  );
}
