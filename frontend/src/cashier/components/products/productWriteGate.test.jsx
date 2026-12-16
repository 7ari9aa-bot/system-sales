/**
 * إضافة وتعديل وأرشفة المنتج كانت مفتوحة للكل في الشاشة.
 *
 * المسارات التلاتة دي محتاجة `products:write` في الخادم (`catalog/routers/_deps.py`)، والموظف
 * اللي معاه `products:read` بس كان بيملا النموذج كله ويضغط «حفظ» وياخد 403 في الآخر. الشاشة لازم
 * تقرا نفس الصلاحية اللي الخادم بيطلبها، والنموذج يبقى للعرض بس مع سبب ظاهر.
 */
import { readFileSync } from "node:fs";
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
  SHOP_SEASONS_KEY: ["shop-seasons"],
  useShopSeasons: () => ({ seasons: ["صيفي", "شتوي", "ربيعي", "خريفي", "طوال العام"] }),
  useShopOptions: () => ({ options: { colours: [], sizeSets: { clothing: ["S", "M", "L"] } } }),
}));

const FRONTEND = new URL("../../../../", import.meta.url);
const read = (rel) => readFileSync(new URL(`src/${rel}`, FRONTEND), "utf8");
const form = read("cashier/components/products/ProductForm.jsx");
const editor = read("cashier/components/products/ProductEditor.jsx");
const details = read("cashier/components/inventory/ProductDetailsDialog.jsx");
const deps = readFileSync(new URL("../backend/app/modules/catalog/routers/_deps.py", FRONTEND), "utf8");

function draw(props) {
  const qc = new QueryClient();
  return renderToStaticMarkup(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ProductForm onSubmit={() => {}} onCancel={() => {}} {...props} />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

describe("the product form honours products:write", () => {
  it("says the form is read-only, by name, when the grant is missing", () => {
    const html = draw({ canWrite: false });
    expect(html).toContain('data-testid="product-form-readonly"');
    expect(html).toContain("صلاحية تعديل المنتجات");
  });

  it("says nothing about permissions when the grant is there", () => {
    const html = draw({ canWrite: true });
    expect(html).not.toContain('data-testid="product-form-readonly"');
  });

  it("wires the save button to the grant, not only to form validity", () => {
    expect(form).toMatch(/disabled=\{!canSave \|\| isSaving \|\| !canWrite\}/);
  });
});

describe("the editor reads the same code the server asks for", () => {
  it("asks products:write — the code on every catalog write route", () => {
    expect(deps).toContain('require_permission("products:write")');
    expect(editor).toMatch(/mayWrite\(access, PRODUCTS_WRITE\)/);
  });

  it("refuses before the first write call, so a keyboard submit cannot slip past the button", () => {
    const guard = editor.indexOf("if (!canWrite)");
    expect(guard).toBeGreaterThan(-1);
    expect(guard).toBeLessThan(editor.indexOf("create.mutateAsync"));
    expect(editor).toMatch(/return;\s*\}\s*try \{/);
  });
});

describe("archiving a product is a catalog write too", () => {
  it("disables the archive button and names the missing permission", () => {
    expect(details).toMatch(/mayWrite\(access, PRODUCTS_WRITE\)/);
    expect(details).toMatch(/disabled=\{!canWrite\}/);
    expect(details).toContain('data-testid="archive-readonly"');
  });
});
