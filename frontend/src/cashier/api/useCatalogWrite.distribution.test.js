import { describe, expect, it, vi, beforeEach } from "vitest";

const createProduct = vi.fn();
const openingStockBatch = vi.fn();
vi.mock("./catalogApi", () => ({
  catalogApi: {
    createProduct: (...args) => createProduct(...args),
    openingStockBatch: (...args) => openingStockBatch(...args),
  },
}));

import { saveProductWithDistribution } from "./useCatalogWrite";

const shops = [
  { id: "w-shop", name: "المحل", is_active: true },
  { id: "w-store", name: "المخزن", is_active: true },
];
const base = {
  name: "تيشيرت",
  warehouses: shops,
  variants: [{ id: "r1", sku: "SKU-1", color: "أسود", size: "M", sellPrice: "300", stock: 40, alloc: { "w-store": 30 } }],
};

describe("creating a product with the balance split over warehouses", () => {
  beforeEach(() => {
    createProduct.mockReset();
    openingStockBatch.mockReset();
  });

  it("sends the shop's share to intake and one atomic opening-stock batch for the warehouse share", async () => {
    createProduct.mockResolvedValue({ product: { id: "p-1" }, variants: [{ id: "v-1", sku: "SKU-1" }] });
    openingStockBatch.mockResolvedValue({ movements: [{ id: "mv-1", reason: "opening_stock" }] });

    await saveProductWithDistribution(base, "w-shop");

    const [payload, opts] = createProduct.mock.calls[0];
    expect(opts.warehouseId).toBe("w-shop");
    expect(payload.variants[0].stock).toBe(10);
    // ONE atomic opening-stock batch for every warehouse leg, intent-keyed
    // so a retry replays — never one adjustment movement per warehouse.
    expect(openingStockBatch).toHaveBeenCalledTimes(1);
    expect(openingStockBatch.mock.calls[0][0]).toEqual([
      { variantId: "v-1", warehouseId: "w-store", quantity: 30, unitCost: undefined },
    ]);
    expect(openingStockBatch.mock.calls[0][1].idempotencyKey).toMatch(/^pos-/);
  });

  it("keeps the product saved and reports the warehouse that failed", async () => {
    createProduct.mockResolvedValue({ product: { id: "p-1" }, variants: [{ id: "v-1", sku: "SKU-1" }] });
    openingStockBatch.mockRejectedValue(new Error("المخزن مقفول"));

    const created = await saveProductWithDistribution(base, "w-shop");

    expect(created.product.id).toBe("p-1");
    expect(created.distribution.failed).toHaveLength(1);
    expect(created.distribution.failed[0]).toMatchObject({ warehouseId: "w-store", quantity: 30, message: "المخزن مقفول" });
  });

  it("does not move anything when the whole balance stays in one warehouse", async () => {
    createProduct.mockResolvedValue({ product: { id: "p-1" }, variants: [{ id: "v-1", sku: "SKU-1" }] });

    await saveProductWithDistribution({ ...base, variants: [{ ...base.variants[0], alloc: {} }] }, "w-shop");

    expect(createProduct.mock.calls[0][0].variants[0].stock).toBe(40);
    expect(openingStockBatch).not.toHaveBeenCalled();
  });
});
