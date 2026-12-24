import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

// UX pass Part 2, finding 11: right after saving the first product the list
// "looked empty". The create mutation invalidates the catalog queries, so on
// arrival the page holds the CACHED empty page (rows: [], total: 0) while the
// refetch is in flight. isLoading is false then (data exists), so the page
// asserted "لا توجد منتجات معروضة للبيع بعد" + "لا منتجات بعد — ابدأ بتعريف أول منتج" — a false empty
// state — until the refetch landed. A blocking assertion (empty / zero) must
// wait for the authoritative answer; rows already on screen stay (SWR).
const state = vi.hoisted(() => ({ page: null }));

vi.mock("@/cashier/api/useCatalogList", () => ({
  PAGE_SIZE: 50,
  useBulkUpdateProducts: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDuplicateProduct: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyMutation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyOverview: () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() }),
  useCatalogPage: () => state.page,
  useSetProductStatus: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useCategories: () => ({ data: [] }),
  useBrands: () => ({ data: [] }),
}));
vi.mock("@/cashier/api/useStock", () => ({ useStockSeasons: () => ({ data: [] }) }));

import ProductsCatalogPage from "./ProductsCatalogPage";

const html = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <ProductsCatalogPage />
    </MemoryRouter>,
  );

const ROW = {
  id: "p-1",
  title: "قميص اختبار",
  slug: "tee",
  status: "active",
  priceMin: "110.00",
  priceMax: "110.00",
  variantCount: 4,
  skus: ["SKU-1"],
  season: null,
  material: null,
  categoryId: null,
  brandId: null,
  imageUrl: null,
};

describe("products catalog transient states", () => {
  it("cached empty page + refetch in flight shows loading, never the false empty state or a zero count", () => {
    state.page = { data: { rows: [], total: 0, hasMore: false }, isLoading: false, isFetching: true };
    const out = html();
    expect(out).toContain("جارٍ تحميل المنتجات");
    expect(out).not.toContain("لا توجد منتجات معروضة للبيع بعد");
    expect(out).not.toContain("لا منتجات بعد — ابدأ بتعريف أول منتج");
  });

  it("first load (no data yet) shows loading and no zero count", () => {
    state.page = { data: undefined, isLoading: true, isFetching: true };
    const out = html();
    expect(out).toContain("جارٍ تحميل المنتجات");
    expect(out).not.toContain("لا منتجات بعد — ابدأ بتعريف أول منتج");
  });

  it("a settled empty catalog still shows the real empty state", () => {
    state.page = { data: { rows: [], total: 0, hasMore: false }, isLoading: false, isFetching: false };
    const out = html();
    expect(out).toContain("لا توجد منتجات معروضة للبيع بعد");
    expect(out).toContain("لا منتجات بعد — ابدأ بتعريف أول منتج");
  });

  it("rows already on screen stay during a background refetch (no blanking)", () => {
    state.page = { data: { rows: [ROW], total: 1, hasMore: false }, isLoading: false, isFetching: true };
    const out = html();
    expect(out).toContain("قميص اختبار");
    expect(out).not.toContain("جارٍ تحميل المنتجات");
  });
});
