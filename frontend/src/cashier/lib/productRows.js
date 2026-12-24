/**
 * سطر صفحة المنتجات: صف واحد لكل منتج في الكتالوج (مش لكل رصيد في المخزن).
 *
 * شاشة المخزون بتعرض التركيبات وأرصدتها؛ دي بتعرض الموديل نفسه: اسمه، تصنيفه، ماركته،
 * موسمه، خامته، عدد تركيباته، ونطاق سعره. الفلترة هنا على الكتالوج فقط، فمنتج مالوش رصيد
 * في أي مخزن لسه بيظهر — لأنه موجود فعلًا ويحتاج تعديل أو أرشفة.
 */
import { currencySign } from "@/cashier/lib/format";
import { foldedIncludes } from "@/cashier/lib/searchText";

const money = (value) => {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
};

export const PRODUCT_STATUS = {
  active: { label: "متاح للبيع", labelKey: "catalog.status.active", tone: "bg-[#eaf7ee] text-[#1e7a3c] border-[#bfe6cb]" },
  draft: { label: "مسودة", labelKey: "catalog.status.draft", tone: "bg-[#fdf3e4] text-[#96631a] border-[#f2ddb6]" },
  archived: { label: "مؤرشف", labelKey: "catalog.status.archived", tone: "bg-[#f1efec] text-muted-foreground border-border" },
};

export function toProductRow(product = {}, term = "") {
  const allVariants = Array.isArray(product.variants) ? product.variants : [];
  // Searching «بيج» must total the beige variants only: aggregating every
  // colour made the card claim the whole model's stock for one colour.
  const tokens = String(term ?? "").trim().split(/\s+/).filter(Boolean);
  const variantText = (v) => [v.sku, v.barcode, ...Object.values(v.option_values ?? {})].join(" ");
  // «بيج» sits in the hoodie's NAME: title matching vouched for its grey
  // variants too, inflating counts and hiding the matched-only badge. A
  // word some variant matches by colour/size/SKU/barcode is variant-scoped
  // — only those variants count; the name only satisfies words no variant
  // matches (هودي، قميص). Same rule as the backend stock/till search.
  const scoped = tokens.map((tok) => allVariants.some((v) => foldedIncludes(variantText(v), tok)));
  const matched = tokens.length
    ? allVariants.filter((v) =>
        tokens.every((tok, i) =>
          scoped[i]
            ? foldedIncludes(variantText(v), tok)
            : foldedIncludes(product.title ?? "", tok) ||
              foldedIncludes(product.slug ?? "", tok) ||
              foldedIncludes(v.title ?? "", tok) ||
              foldedIncludes(variantText(v), tok),
        ),
      )
    : [];
  // A search that matches no single variant (beige-L + grey-M for
  // «بيج M») must say 0 matched, never fall back to whole-model totals.
  const matchedOnly = tokens.length > 0 && matched.length < allVariants.length;
  const variants = tokens.length ? matched : allVariants;
  const prices = variants.map((v) => money(v.price)).filter((n) => n !== null);
  const active = variants.filter((v) => v.is_active !== false);
  const image = Array.isArray(product.images) ? product.images[0] : null;
  return {
    id: String(product.id ?? ""),
    title: String(product.title ?? "").trim(),
    slug: String(product.slug ?? ""),
    status: String(product.status ?? "active"),
    season: String(product.season ?? "").trim(),
    material: String(product.material ?? "").trim(),
    categoryId: product.category_id ? String(product.category_id) : "",
    brandId: product.brand_id ? String(product.brand_id) : "",
    variantCount: variants.length,
    totalVariantCount: allVariants.length,
    matchedOnly,
    // No quantities on this page (HAMED model): pieces live in purchases /
    // inventory, so the row contract carries no stock total at all.
    activeVariantCount: active.length,
    skus: variants.map((v) => String(v.sku ?? "")).filter(Boolean),
    barcodes: variants.map((v) => String(v.barcode ?? "")).filter(Boolean),
    priceFrom: prices.length ? Math.min(...prices) : null,
    priceTo: prices.length ? Math.max(...prices) : null,
    imageUrl: image?.url ?? image?.thumb_url ?? null,
  };
}

/** النص اللي التاجر بيدوّر بيه: الاسم، المعرّف، أو أي SKU جوه المنتج. */
function matchesTerm(row, term) {
  if (!term) return true;
  const needle = term.trim().toLowerCase();
  if (!needle) return true;
  if (row.title.toLowerCase().includes(needle)) return true;
  if (row.slug.toLowerCase().includes(needle)) return true;
  return row.skus.some((sku) => sku.toLowerCase().includes(needle));
}

/**
 * status: "" يعني الكل. "active" بيفصل المؤرشف والمسودة، عشان الشاشة الافتراضية
 * تعرض اللي بيتباع فعلًا من غير ما تخفي الباقي عن اللي بيدوّر عليه.
 */
export function filterProductRows(rows = [], filters = {}) {
  const { term = "", categoryId = "", brandId = "", season = "", material = "", status = "" } =
    filters;
  return rows.filter(
    (row) =>
      matchesTerm(row, term) &&
      (!categoryId || row.categoryId === categoryId) &&
      (!brandId || row.brandId === brandId) &&
      (!season || row.season === season) &&
      (!material || row.material === material) &&
      (!status || row.status === status),
  );
}

export function sortProductRows(rows = []) {
  return [...rows].sort((a, b) => a.title.localeCompare(b.title, "ar"));
}

/** "١٢٠ – ٢٥٠ ج.م"، أو رقم واحد لو كل التركيبات بنفس السعر، أو شرطة لو مفيش سعر. */
export function priceRangeLabel(row, format = (n) => String(n)) {
  if (row.priceFrom === null) return "—";
  if (row.priceFrom === row.priceTo) return `\u2068${format(row.priceFrom)} ${currencySign()}\u2069`;
  return `\u2068${format(row.priceFrom)} – ${format(row.priceTo)} ${currencySign()}\u2069`;
}

/** عدّاد الحالات للشرايط فوق الجدول. */
export function statusCounts(rows = []) {
  return rows.reduce(
    (acc, row) => ({ ...acc, [row.status]: (acc[row.status] ?? 0) + 1 }),
    { active: 0, draft: 0, archived: 0 },
  );
}

/** Price text without zero-decimal filler: 450 not 450.00, 450.50 stays. */
export function formatPriceValue(format, value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return format(n, Number.isInteger(n) ? 0 : 2);
}
