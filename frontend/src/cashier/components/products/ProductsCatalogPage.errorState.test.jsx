/**
 * A failed catalog load must say so (with a retry), never render as an
 * empty catalog — "لا توجد منتجات" on a network failure tells the owner
 * their products are gone. Failing-first (review team 1, 2026-12-08).
 */
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ query: null }));

vi.mock("@/cashier/api/useCatalogList", () => ({
  PAGE_SIZE: 50,
  useBulkUpdateProducts: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDuplicateProduct: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyMutation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyOverview: () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() }),
  useCatalogPage: () => state.query,
  useSetProductStatus: () => ({ mutateAsync: vi.fn(), isPending: false }),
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

describe("products catalog error state", () => {
  it("shows a load error with retry instead of the empty state", () => {
    state.query = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error("boom"),
      refetch: vi.fn(),
    };
    const markup = html();
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("تعذّر تحميل المنتجات");
    expect(markup).toContain("حاول مرة أخرى");
    expect(markup).not.toContain("لا توجد منتجات معروضة للبيع بعد");
  });

  it("keeps the honest empty state when the load succeeds with no rows", () => {
    state.query = {
      data: { rows: [], total: 0 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    };
    const markup = html();
    expect(markup).toContain("لا توجد منتجات معروضة للبيع بعد");
    expect(markup).not.toContain("تعذّر تحميل المنتجات");
  });
});
