import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import ProductForm from "./ProductForm";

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
    expect(html).toContain("+ إضافة موديل آخر");
    expect(html).toContain("موديل واحد");
    expect(html).toContain("5 موديلات");
    expect(html).toContain("10 موديلات");
    expect(html).toContain("20 موديل");
    expect(html).toContain("حفظ الموديل (0 قطعة)");
  });

  it("does not render duplicate separate mode buttons in the form", () => {
    const html = draw();
    expect(html).not.toContain("توريد دفعة موديلات سريعة (إدخال متعدد)");
  });
});
