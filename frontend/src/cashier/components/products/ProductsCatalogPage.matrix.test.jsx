// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

// Phase 3: the parent product expands to its size × colour matrix. The
// list row only aggregates, so the panel reads the product detail —
// these tests pin the expand contract (aria-expanded/controls, one open
// at a time) and the panel's loading / error / empty / matrix states.
const state = vi.hoisted(() => ({ matrixQuery: null }));

vi.mock("@/cashier/api/useCatalogList", () => ({
  PAGE_SIZE: 50,
  useCatalogPage: () => ({
    data: {
      total: 1,
      hasMore: false,
      rows: [
        {
          id: "p-1",
          title: "هودي بيج",
          slug: "hoodie",
          status: "active",
          variantCount: 3,
          totalVariantCount: 3,
          matchedOnly: false,
          stockPieces: 8,
          skus: ["SKU-1"],
          barcodes: [],
          priceFrom: 250,
          priceTo: 250,
          season: "",
          material: "",
          categoryId: "",
          brandId: "",
          imageUrl: null,
        },
      ],
    },
    isLoading: false,
    isFetching: false,
  }),
  useSetProductStatus: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useCategories: () => ({ data: [] }),
  useBrands: () => ({ data: [] }),
}));
vi.mock("@/cashier/api/useStock", () => ({ useStockSeasons: () => ({ data: [] }) }));
vi.mock("@/cashier/api/useProductMatrix", () => ({
  useProductVariants: () => state.matrixQuery,
}));

import ProductsCatalogPage from "./ProductsCatalogPage";

// jsdom has no matchMedia; useIsMobile subscribes to it on mount.
window.matchMedia ??= (query) => ({
  matches: false,
  media: query,
  addEventListener: () => {},
  removeEventListener: () => {},
});

afterEach(cleanup);

const renderPage = () =>
  render(
    <MemoryRouter>
      <ProductsCatalogPage />
    </MemoryRouter>,
  );

const variant = (over) => ({
  id: Math.random().toString(36).slice(2),
  sku: "",
  price: "250.00",
  stock: 0,
  is_active: true,
  option_values: {},
  ...over,
});

describe("products catalog variant matrix", () => {
  it("expands a parent product into colour × size cells and collapses again", () => {
    state.matrixQuery = {
      isLoading: false,
      isError: false,
      data: [
        variant({ sku: "H-BE-M", stock: 3, option_values: { "اللون": "بيج", "المقاس": "M" } }),
        variant({ sku: "H-BE-L", stock: 0, option_values: { "اللون": "بيج", "المقاس": "L" } }),
        variant({ sku: "H-BK-M", stock: 5, option_values: { "اللون": "أسود", "المقاس": "M" } }),
      ],
    };
    renderPage();
    const toggle = screen.getByRole("button", { name: /عرض التركيبات/ });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText(/بالمقاس واللون/)).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(toggle.getAttribute("aria-controls")).toBe("catalog-matrix-p-1");
    expect(document.getElementById("catalog-matrix-p-1")).not.toBeNull();
    expect(screen.getByText(/تركيبات «هودي بيج» بالمقاس واللون/)).toBeTruthy();
    // Zero stock says so in words; the missing أسود/L cell is not a zero.
    expect(screen.getByText("نفد")).toBeTruthy();
    expect(screen.getByText(/لا توجد تركيبة أسود مقاس L/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /إخفاء التركيبات/ }));
    expect(screen.queryByText(/بالمقاس واللون/)).toBeNull();
  });

  it("shows loading, then an honest error with retry, never an empty matrix", () => {
    state.matrixQuery = { isLoading: true, isError: false, data: undefined };
    const { rerender } = renderPage();
    fireEvent.click(screen.getByRole("button", { name: /عرض التركيبات/ }));
    expect(screen.getByRole("status", { name: /جارٍ تحميل التركيبات/ })).toBeTruthy();

    const refetch = vi.fn();
    state.matrixQuery = { isLoading: false, isError: true, data: undefined, refetch };
    rerender(
      <MemoryRouter>
        <ProductsCatalogPage />
      </MemoryRouter>,
    );
    expect(screen.getByRole("alert").textContent).toContain("تعذّر تحميل التركيبات");
    fireEvent.click(screen.getByRole("button", { name: /حاول مرة أخرى/ }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("a product with no variants says so and points at Edit", () => {
    state.matrixQuery = { isLoading: false, isError: false, data: [] };
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: /عرض التركيبات/ }));
    expect(screen.getByText("لا تركيبات لهذا المنتج بعد")).toBeTruthy();
    expect(screen.getByText(/من «تعديل» المنتج/)).toBeTruthy();
  });
});
