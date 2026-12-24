// @vitest-environment jsdom
/**
 * Products page completion (HAMED model 2026-12-24): selection + bulk bar,
 * duplicate, stale strip, and NO quantities anywhere on the page.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  query: null,
  bulk: vi.fn(async () => ({ product_count: 1, changed: 1 })),
  duplicate: vi.fn(async () => ({ id: "copy-1", status: "draft" })),
}));

const ROW = {
  id: "p-1",
  title: "هودي قطن ثقيل بسحّاب أمامي وجيب كنغر — إصدار الشتاء",
  slug: "hoodie",
  status: "active",
  season: "شتاء 26",
  material: "قطن",
  categoryId: "",
  brandId: "",
  variantCount: 6,
  totalVariantCount: 6,
  matchedOnly: false,
  activeVariantCount: 6,
  skus: ["SKU-0001-0101"],
  barcodes: ["6221000000000"],
  priceFrom: 450,
  priceTo: 500,
  imageUrl: null,
};

vi.mock("@/cashier/api/useCatalogList", () => ({
  PAGE_SIZE: 50,
  useCatalogPage: () => state.query,
  useSetProductStatus: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBulkUpdateProducts: () => ({ mutateAsync: state.bulk, isPending: false }),
  useDuplicateProduct: () => ({ mutateAsync: state.duplicate, isPending: false }),
  useTaxonomyMutation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTaxonomyOverview: () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() }),
}));
vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useCategories: () => ({ data: [{ id: "c-1", name: "ملابس رجالي" }] }),
  useBrands: () => ({ data: [] }),
}));
vi.mock("@/cashier/api/useStock", () => ({ useStockSeasons: () => ({ data: ["شتاء 26"] }) }));

window.matchMedia =
  window.matchMedia ||
  ((query) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));

import ProductsCatalogPage from "./ProductsCatalogPage";

const renderPage = () =>
  render(
    <MemoryRouter>
      <ProductsCatalogPage />
    </MemoryRouter>,
  );

const ready = (over = {}) => ({
  data: { rows: [ROW], total: 1, hasMore: false },
  isLoading: false,
  isFetching: false,
  isError: false,
  refetch: vi.fn(),
  ...over,
});

describe("products page — model completion", () => {
  afterEach(() => cleanup());
  it("shows no quantities and a price without zero decimals", () => {
    state.query = ready();
    const { container } = renderPage();
    expect(container.textContent).not.toContain("قطعة");
    expect(container.textContent).not.toContain("الرصيد");
    expect(container.textContent).toContain("450");
    expect(container.textContent).not.toContain("450.00");
    expect(container.textContent).toContain("الكميات تُسجَّل من المشتريات");
  });

  it("selecting a card opens the bulk bar with labels handoff", () => {
    state.query = ready();
    renderPage();
    fireEvent.click(screen.getByLabelText(/تحديد هودي/));
    expect(screen.getByText(/محدد:/)).toBeTruthy();
    expect(screen.getByText("تعديل السعر")).toBeTruthy();
    expect(screen.getByText("نقل لتصنيف")).toBeTruthy();
    expect(screen.getByText("طباعة ملصقات").closest("a").getAttribute("href")).toBe(
      "/cashier/labels?products=p-1",
    );
    fireEvent.click(screen.getByText("إلغاء التحديد"));
    expect(screen.queryByText(/محدد:/)).toBeNull();
  });

  it("bulk archive goes through the bulk mutation once", async () => {
    state.query = ready();
    state.bulk.mockClear();
    renderPage();
    fireEvent.click(screen.getByLabelText(/تحديد هودي/));
    const archiveButtons = screen.getAllByText("أرشفة");
    fireEvent.click(archiveButtons[0]);
    expect(state.bulk).toHaveBeenCalledTimes(1);
    expect(state.bulk.mock.calls[0][0]).toMatchObject({ action: "archive", productIds: ["p-1"] });
    expect(state.bulk.mock.calls[0][0].idempotencyKey).toBeTruthy();
  });

  it("duplicate copies to a draft through the mutation", () => {
    state.query = ready();
    state.duplicate.mockClear();
    renderPage();
    fireEvent.click(screen.getByLabelText(/نسخ هودي/));
    expect(state.duplicate).toHaveBeenCalledTimes(1);
    expect(state.duplicate.mock.calls[0][0]).toMatchObject({ id: "p-1", copyImages: false });
  });

  it("a failed background refresh says the shown data is stale", () => {
    state.query = ready({ isError: true, error: new Error("boom") });
    renderPage();
    expect(screen.getByText(/المعروض قديم/)).toBeTruthy();
    expect(screen.getByText(/هودي قطن/)).toBeTruthy();
  });

  it("header carries taxonomy and export beside add", () => {
    state.query = ready();
    renderPage();
    expect(screen.getByText("التصنيفات والعلامات")).toBeTruthy();
    expect(screen.getByText("تصدير")).toBeTruthy();
    expect(screen.getByText("إضافة منتج")).toBeTruthy();
  });
});
