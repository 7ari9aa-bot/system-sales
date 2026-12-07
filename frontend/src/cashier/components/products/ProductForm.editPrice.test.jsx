// @vitest-environment jsdom
/**
 * Sweep-D (b), 2026-12-07: the product EDIT page opened with an EMPTY default
 * sell price while its 4 variants carried 450 EGP, and Save stayed disabled
 * with "سعر البيع يجب أن يكون أكبر من صفر".
 *
 * This drives the REAL ProductForm in edit mode with the REAL productToForm
 * shape (no stub of canSave): the price field must show the variants' 450
 * and the save button must be enabled without the merchant re-typing a price
 * the product already has.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProductForm from "./ProductForm";
import { productToForm } from "@/cashier/api/productEdit";

vi.setConfig({ testTimeout: 120000 });

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

const mockState = vi.hoisted(() => ({
  warehouses: [{ id: "w-1", name: "المخزن الرئيسي", is_active: true }],
}));

vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useWarehouses: () => ({ data: mockState.warehouses }),
  useNextSkuBase: () => ({ data: "SKU-0001" }),
  useExistingSkus: () => ({ data: [] }),
  useCategories: () => ({ data: [{ id: "c-1", name: "بلوزات" }] }),
  useBrands: () => ({ data: [] }),
  useCreateCategory: () => ({ mutateAsync: vi.fn() }),
  useCreateBrand: () => ({ mutateAsync: vi.fn() }),
}));

vi.mock("@/cashier/api/useStock", () => ({
  useStockSeasons: () => ({ data: [] }),
  useStockMaterials: () => ({ data: [] }),
}));

vi.mock("@/cashier/api/useShopOptions", () => ({
  SHOP_SEASONS_KEY: ["shop-seasons"],
  useShopSeasons: () => ({ seasons: ["صيفي", "شتوي", "ربيعي", "خريفي", "طوال العام"] }),
  useShopOptions: () => ({
    options: {
      colours: [
        { name: "أسود", hex: "#111111" },
        { name: "أبيض", hex: "#ffffff" },
      ],
      sizeSets: { clothing: ["S", "M", "L", "XL"] },
    },
  }),
}));

vi.mock("@/cashier/api/productImage", () => ({
  bindProductImage: vi.fn(),
  deleteProductImage: vi.fn(),
  reorderProductImages: vi.fn(),
  retryFailedImages: vi.fn(),
  imageProblem: () => null,
  imagesOf: () => [],
}));

vi.mock("@/cashier/api/catalogApi", () => ({
  catalogApi: { saveShopColours: vi.fn().mockResolvedValue(undefined) },
  resolveSkuBase: ({ serverBase }) => serverBase ?? "SKU-0001",
}));

const toastMock = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
  info: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: toastMock,
}));

// The live store's product from the sweep: 4 variants, every one 450 EGP.
const backendProduct = {
  id: "p1",
  title: "تيشيرت اختبار لونا",
  description: "",
  category_id: "c-1",
  brand_id: null,
  variants: [
    { id: "v1", sku: "SKU-1", price: "450.00", option_values: { color: "أسود", size: "M" }, is_active: true },
    { id: "v2", sku: "SKU-2", price: "450.00", option_values: { color: "أسود", size: "L" }, is_active: true },
    { id: "v3", sku: "SKU-3", price: "450.00", option_values: { color: "أبيض", size: "M" }, is_active: true },
    { id: "v4", sku: "SKU-4", price: "450.00", option_values: { color: "أبيض", size: "L" }, is_active: true },
  ],
};

function drawEdit() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onSubmit = vi.fn();
  const product = productToForm(backendProduct);
  render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ProductForm product={product} onSubmit={onSubmit} onCancel={() => {}} canWrite />
      </QueryClientProvider>
    </MemoryRouter>
  );
  return { onSubmit };
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("ProductForm edit: the default sell price is hydrated from the variants", () => {
  it("shows the variants' 450 in the price field instead of an empty field", () => {
    drawEdit();
    // No jest-dom matchers in this repo's setup: plain DOM properties.
    expect(screen.getByPlaceholderText("مثال: 450").value).toBe("450.00");
  });

  it("leaves Save enabled on an untouched, correctly priced product", () => {
    drawEdit();
    expect(screen.getByRole("button", { name: /حفظ تعديلات الموديل/ }).disabled).toBe(false);
  });
});
