import { describe, expect, it, vi, beforeEach } from "vitest";

const createProduct = vi.fn();
const moveStock = vi.fn();
vi.mock("./catalogApi", () => ({
  catalogApi: {
    createProduct: (...args) => createProduct(...args),
    moveStock: (...args) => moveStock(...args),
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
    moveStock.mockReset();
  });

  it("sends the whole distribution inside the one intake request (atomic)", async () => {
    createProduct.mockResolvedValue({ product: { id: "p-1" }, variants: [{ id: "v-1", sku: "SKU-1" }] });

    const created = await saveProductWithDistribution(base, "w-shop");

    const [payload, opts] = createProduct.mock.calls[0];
    expect(opts.warehouseId).toBe("w-shop");
    expect(payload.variants[0].stock).toBe(40);
    expect(payload.variants[0].allocations).toEqual([
      { warehouseId: "w-shop", quantity: 10 },
      { warehouseId: "w-store", quantity: 30 },
    ]);
    // No second request: a failure cannot leave a half-distributed product,
    // and a retry cannot re-apply a movement that already landed.
    expect(moveStock).not.toHaveBeenCalled();
    expect(created.distribution.failed).toEqual([]);
    expect(created.distribution.planned).toHaveLength(1);
  });

  it("a failed save saves nothing and the error reaches the caller", async () => {
    createProduct.mockRejectedValue(new Error("المخزن مقفول"));
    await expect(saveProductWithDistribution(base, "w-shop")).rejects.toThrow("المخزن مقفول");
    expect(moveStock).not.toHaveBeenCalled();
  });

  it("does not move anything when the whole balance stays in one warehouse", async () => {
    createProduct.mockResolvedValue({ product: { id: "p-1" }, variants: [{ id: "v-1", sku: "SKU-1" }] });

    await saveProductWithDistribution({ ...base, variants: [{ ...base.variants[0], alloc: {} }] }, "w-shop");

    expect(createProduct.mock.calls[0][0].variants[0].stock).toBe(40);
    expect(moveStock).not.toHaveBeenCalled();
  });
});
