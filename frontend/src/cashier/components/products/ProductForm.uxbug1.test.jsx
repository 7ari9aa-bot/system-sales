// @vitest-environment jsdom
/**
 * UX-pass bug 1 (2026-12-06, /cashier/products/new): a complete valid product —
 * «تيشيرت اختبار لونا»، فئة «بلوزات»، سعر بيع 450، تكلفة 250، كمية 100، لونان
 * (أسود، أبيض) × مقاسان (M، L)، 4 تركيبات × 25 قطعة = 100، باركودات مملوءة يدوياً —
 * leaves «حفظ الموديل (100 قطعة)» permanently disabled with no error.
 *
 * This drives the REAL ProductForm through the same steps (no stub of canSave):
 * fill the fields, pick colours/sizes, generate the matrix, fill the barcodes,
 * then assert the save button is enabled and the submit fires.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProductForm from "./ProductForm";

// The shared VM is slow: a full fill-the-form flow takes ~12–27s wall time in
// jsdom (render alone ~5s), so the default 5s test timeout flakes.
vi.setConfig({ testTimeout: 120000 });

// jsdom has no ResizeObserver; the variants matrix measures its container with one.
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

const mockState = vi.hoisted(() => ({
  // What the live store had after opening its shift: bootstrapPos() ensured one
  // default warehouse, so the form normally sees exactly one active warehouse.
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

function draw(props = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onSubmit = vi.fn();
  const utils = render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <ProductForm onSubmit={onSubmit} onCancel={() => {}} canWrite {...props} />
      </QueryClientProvider>
    </MemoryRouter>
  );
  return { ...utils, onSubmit };
}

function fillBasics() {
  fireEvent.change(screen.getByPlaceholderText("مثال: فستان ورد"), {
    target: { value: "تيشيرت اختبار لونا" },
  });
  fireEvent.change(screen.getByPlaceholderText("مثال: 450"), { target: { value: "450" } });
  fireEvent.change(screen.getByPlaceholderText("اتركها فارغة إن لم تكن التكلفة معروفة"), {
    target: { value: "250" },
  });
  fireEvent.change(screen.getByPlaceholderText("0 = تعريف المنتج فقط"), { target: { value: "100" } });
}

function pickVariants() {
  fireEvent.click(screen.getByRole("button", { name: "أسود" }));
  fireEvent.click(screen.getByRole("button", { name: "أبيض" }));
  fireEvent.click(screen.getByRole("button", { name: "M" }));
  fireEvent.click(screen.getByRole("button", { name: "L" }));
}

function generate() {
  fireEvent.click(screen.getByRole("button", { name: /توليد جدول المقاسات والألوان/ }));
}

function fillBarcodes() {
  const inputs = screen.getAllByPlaceholderText("اضغط «توليد الباركودات»");
  expect(inputs).toHaveLength(4);
  inputs.forEach((input, i) => {
    fireEvent.change(input, { target: { value: `622000000001${i + 1}` } });
  });
}

function saveButton() {
  return screen.getByRole("button", { name: /حفظ (الموديل|تعريف المنتج)/ });
}

beforeEach(() => {
  localStorage.clear();
  mockState.warehouses = [{ id: "w-1", name: "المخزن الرئيسي", is_active: true }];
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("UX bug 1: a complete valid product must be saveable", () => {
  it("enables save for the exact UX repro (price entered before generating)", () => {
    const { onSubmit } = draw();
    fillBasics();
    pickVariants();
    generate();
    fillBarcodes();

    expect(saveButton().textContent).toContain("100 قطعة");
    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0].variants).toHaveLength(4);
  });

  it("enables save when the matrix was generated BEFORE the price was typed", () => {
    const { onSubmit } = draw();
    // Name + quantity first, colours/sizes, generate while the price is still empty…
    fireEvent.change(screen.getByPlaceholderText("مثال: فستان ورد"), {
      target: { value: "تيشيرت اختبار لونا" },
    });
    fireEvent.change(screen.getByPlaceholderText("0 = تعريف المنتج فقط"), { target: { value: "100" } });
    pickVariants();
    generate();
    // …then the price is entered afterwards.
    fireEvent.change(screen.getByPlaceholderText("مثال: 450"), { target: { value: "450" } });

    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("enables save for a shop that has no warehouse yet", () => {
    mockState.warehouses = [];
    const { onSubmit } = draw();
    fillBasics();
    pickVariants();
    generate();
    fillBarcodes();

    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("stays disabled without a write grant (control: the gate itself still works)", () => {
    const { onSubmit } = draw({ canWrite: false });
    fillBasics();
    pickVariants();
    generate();
    fillBarcodes();

    expect(saveButton().disabled).toBe(true);
    fireEvent.click(saveButton());
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("heals a draft that was autosaved in the broken state (price set, rows at 0)", () => {
    // The UX session autosaved its draft continuously, so a reload restores the
    // stuck state: model price 450, four rows still at sellPrice 0. Regenerating
    // must heal those rows instead of reusing them as-is.
    const rows = ["أسود|M", "أسود|L", "أبيض|M", "أبيض|L"].map((key, i) => {
      const [color, size] = key.split("|");
      return {
        id: `row-${i}`,
        color,
        size,
        sku: `SKU-0001-0${i + 1}`,
        barcode: "",
        sellPrice: 0,
        stock: 25,
        reorderLevel: "0",
      };
    });
    localStorage.setItem(
      "fihrist_product_intake_draft_v3_t0_u0",
      JSON.stringify({
        common: {
          categoryId: "c-1",
          brandId: "",
          season: "",
          targetGender: "",
          sizePreset: "clothing",
          warehouseId: "w-1",
        },
        models: [
          {
            id: "model-1",
            modelNumber: 1,
            name: "تيشيرت اختبار لونا",
            brandId: "",
            sellPrice: "450",
            unitCost: "250",
            totalQuantity: "100",
            threshold: "",
            colors: ["أسود", "أبيض"],
            sizes: ["M", "L"],
            rows,
            status: "idle",
            createdProductId: null,
            errorMsg: null,
            idempotencyKey: "intake-draft",
          },
        ],
        savedAt: Date.now(),
      })
    );
    const { onSubmit } = draw();
    expect(saveButton().disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "إعادة التوليد" }));
    expect(saveButton().disabled).toBe(false);
    fireEvent.click(saveButton());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("explains why save is disabled, and the explanation goes away once fixed", () => {
    draw();
    fireEvent.change(screen.getByPlaceholderText("مثال: فستان ورد"), {
      target: { value: "تيشيرت اختبار لونا" },
    });
    expect(screen.getByRole("alert").textContent).toContain("سعر البيع");
    expect(saveButton().disabled).toBe(true);

    fireEvent.change(screen.getByPlaceholderText("مثال: 450"), { target: { value: "450" } });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(saveButton().disabled).toBe(false);
  });

  it("says what the barcode button will do instead of silently doing nothing", () => {
    draw();
    fillBasics();
    pickVariants();
    generate();

    fireEvent.click(screen.getByRole("button", { name: /توليد الباركودات/ }));
    expect(toastMock.success).toHaveBeenCalledWith(expect.stringContaining("4 تركيبة"));
    expect(screen.getAllByPlaceholderText("يتولّد تلقائيًا عند الحفظ")).toHaveLength(4);
  });
});

describe("UX bug 1 side glitches on the same page", () => {
  it("deselecting a colour/size drops its generated rows", () => {
    draw();
    fillBasics();
    pickVariants();
    generate();
    expect(screen.getAllByPlaceholderText("اضغط «توليد الباركودات»")).toHaveLength(4);

    fireEvent.click(screen.getByRole("button", { name: "أسود" }));
    expect(screen.getAllByPlaceholderText("اضغط «توليد الباركودات»")).toHaveLength(2);
  });

  it("the inventory summary counts real generated rows, not the phantom default row", () => {
    draw();
    // Before generating there is no variant table at all.
    // P4: الملخص سطر واحد لا كارت — نفس الحقيقة بصياغة السطر.
    expect(screen.getByText(/ملخص المخزون:/).parentElement.textContent).toContain("لم تُولَّد بعد");
  });
});
