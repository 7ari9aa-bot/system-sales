import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import ProductForm, { isFormDirty } from "./ProductForm";

vi.mock("@/cashier/api/useCatalogWrite", () => ({
  useWarehouses: () => ({ data: [{ id: "w-1", name: "المخزن الرئيسي", is_active: true }] }),
  useNextSkuBase: () => ({ data: "SKU-0010" }),
  useExistingSkus: () => ({ data: [] }),
  useCategories: () => ({ data: [{ id: "c-1", name: "بناطيل" }] }),
  useBrands: () => ({ data: [{ id: "b-1", name: "Zara" }] }),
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
      colours: [],
      sizeSets: {
        clothing: ["S", "M", "L", "XL", "XXL"],
      },
    },
  }),
}));

function draw(props = {}) {
  const qc = new QueryClient();
  return renderToStaticMarkup(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ProductForm onSubmit={() => {}} onCancel={() => {}} {...props} />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe("ProductForm unified single and multi-model intake", () => {
  it("renders the unified model count controls directly on the same page", () => {
    const html = draw();
    expect(html).toContain("عدد الموديلات المطلوب إدخالها:");
    expect(html).toContain("إضافة موديل آخر");
    // P4: شريط الموديلات مختصر — عدد قابل للكتابة وزر إضافة، بلا أزرار أعداد جاهزة.
    expect(html).not.toContain("موديل واحد");
    expect(html).not.toContain("5 موديلات");
    expect(html).not.toContain("10 موديلات");
    expect(html).not.toContain("20 موديل");
    expect(html).toContain("حفظ تعريف المنتج (دون كمية)");
  });

  it("does not render duplicate separate mode buttons in the form", () => {
    const html = draw();
    expect(html).not.toContain("توريد دفعة موديلات سريعة (إدخال متعدد)");
  });

  describe("isFormDirty validation", () => {
    it("returns false for pristine empty models", () => {
      expect(isFormDirty({}, [{ name: "", sellPrice: "", rows: [], colors: [], sizes: [], totalQuantity: "" }])).toBe(false);
    });

    it("returns true when model has a name", () => {
      expect(isFormDirty({}, [{ name: "فستان ورد", sellPrice: "", rows: [] }])).toBe(true);
    });

    it("returns true when model has a sell price", () => {
      expect(isFormDirty({}, [{ name: "", sellPrice: "150", rows: [] }])).toBe(true);
    });

    it("returns true when only the piece cost or threshold was typed (save-blocker reason must show)", () => {
      expect(isFormDirty({}, [{ name: "", sellPrice: "", unitCost: "90", rows: [] }])).toBe(true);
      expect(isFormDirty({}, [{ name: "", sellPrice: "", threshold: "5", rows: [] }])).toBe(true);
    });

    it("returns true when model has variants or colors", () => {
      expect(isFormDirty({}, [{ name: "", sellPrice: "", colors: ["أحمر"], rows: [] }])).toBe(true);
      expect(isFormDirty({}, [{ name: "", sellPrice: "", rows: [{ id: "r1" }] }])).toBe(true);
    });
  });
});
