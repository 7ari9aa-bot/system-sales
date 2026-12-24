import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/cashier/api/useCatalogWrite", () => {
  const list = () => ({ data: [], isLoading: false });
  const mut = () => ({ mutateAsync: async () => ({}) });
  return { useBrands: list, useCategories: list, useCreateBrand: mut, useCreateCategory: mut };
});
vi.mock("@/cashier/api/useShopOptions", () => ({
  SHOP_SEASONS_KEY: ["shop-seasons"],
  useShopSeasons: () => ({ seasons: ["صيفي", "شتوي", "ربيعي", "خريفي", "طوال العام"] }),
  useShopOptions: () => ({ options: { sizeSets: [] } }),
}));

import ProductBasicsSection from "./ProductBasicsSection";

const draw = (form) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ProductBasicsSection
        form={form}
        onPatch={() => {}}
        sizePreset="clothing"
        onSizePresetChange={() => {}}
      />
    </QueryClientProvider>
  );

const base = { name: "فستان", categoryId: "", brandId: "", season: "", targetGender: "" };

describe("the streamlined model basics section", () => {
  it("has a season picker labelled in Arabic with add season button", () => {
    const html = draw(base);
    expect(html).toContain("الموسم");
    expect(html).toContain("+ موسم جديد");
  });

  it("labels target gender strictly as 'الجنس' and excludes previous label", () => {
    const html = draw(base);
    expect(html).toContain("الجنس");
    expect(html).not.toContain("الفئة المستهدفة");
  });

  it("keeps the brand, category, and name pickers", () => {
    const html = draw(base);
    expect(html).toContain("اسم الموديل");
    expect(html).toContain("العلامة التجارية");
    expect(html).toContain("الفئة");
    expect(html).toContain("نظام المقاسات");
  });

  it("offers the optional material and description the catalog always stored", () => {
    const html = draw({ ...base, material: "قطن", description: "فستان صيفي خفيف" });
    expect(html).toContain("الخامة");
    expect(html).toContain("قطن");
    expect(html).toContain("وصف المنتج");
    expect(html).toContain("فستان صيفي خفيف");
  });

  it("still removes unwanted fields: size guide and fit", () => {
    const html = draw(base);
    expect(html).not.toContain("دليل المقاس والتلبيس");
    expect(html).not.toContain("نوع القَصّة");
    expect(html).not.toContain("الوصف والعناية بالقطعة");
  });
});
