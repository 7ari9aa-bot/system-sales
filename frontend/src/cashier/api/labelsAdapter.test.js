import { describe, expect, it } from "vitest";
import { clampLabelQty, countsFromBarcodeLabels, labelProducts, labelRowsFromCounts } from "./labelsAdapter";

const stock = [
  { id: "v1", productId: "p1", productName: "قميص", sku: "S-1", category: "قمصان", color: "أسود", size: "M", barcode: "111", sellPrice: 100, stock: 4 },
  { id: "v2", productId: "p1", productName: "قميص", sku: "S-2", category: "قمصان", color: "أسود", size: "L", barcode: "112", sellPrice: 100, stock: 6 },
  { id: "v3", productId: "p2", productName: "بنطلون", sku: "P-1", category: "بناطيل", color: "أزرق", size: "32", barcode: "", sellPrice: 250, stock: 0 },
];

describe("labelProducts", () => {
  const out = labelProducts(stock);
  it("groups variants under their product", () => {
    expect(out).toHaveLength(2);
    expect(out[0]).toMatchObject({ name: "قميص", variantsCount: 2, totalStock: 10, colors: ["أسود"], sizes: ["M", "L"], category: "قمصان" });
  });
  it("keeps each variant's own barcode and price", () => {
    expect(out[0].variants.map((v) => v.barcode)).toEqual(["111", "112"]);
    expect(out[1].variants[0]).toMatchObject({ barcode: "", price: 250 });
  });
  it("is empty for no stock", () => {
    expect(labelProducts([])).toEqual([]);
    expect(labelProducts(undefined)).toEqual([]);
  });
});

describe("clampLabelQty", () => {
  it("keeps it a whole number between 0 and 999 (a big receipt is not truncated)", () => {
    expect(clampLabelQty("5")).toBe(5);
    expect(clampLabelQty(2.9)).toBe(2);
    expect(clampLabelQty(-3)).toBe(0);
    expect(clampLabelQty(200)).toBe(200);
    expect(clampLabelQty(5000)).toBe(999);
    expect(clampLabelQty("abc")).toBe(0);
  });
});

describe("countsFromBarcodeLabels (server handoff: good qty only)", () => {
  const rows = [
    { variantId: "v1", barcode: "111", needsBarcode: false, qty: 3 },
    { variantId: "v2", barcode: "112", needsBarcode: false, qty: 200 },
    { variantId: "v3", barcode: "", needsBarcode: true, qty: 2 },
  ];
  it("counts sound quantities per variant without the old 99 cap", () => {
    const r = countsFromBarcodeLabels(rows);
    expect(r.counts).toEqual({ v1: 3, v2: 200 });
    expect(r.pieces).toBe(203);
  });
  it("reports variants with no barcode instead of counting them", () => {
    expect(countsFromBarcodeLabels(rows).missing).toEqual(["v3"]);
  });
  it("adds repeated rows of the same variant", () => {
    const r = countsFromBarcodeLabels([
      { variantId: "v1", barcode: "111", qty: 2 },
      { variantId: "v1", barcode: "111", qty: 4 },
    ]);
    expect(r.counts.v1).toBe(6);
  });
  it("is empty for no rows", () => {
    expect(countsFromBarcodeLabels([])).toEqual({ counts: {}, missing: [], pieces: 0 });
    expect(countsFromBarcodeLabels(undefined).pieces).toBe(0);
  });
});

describe("labelRowsFromCounts", () => {
  it("carries each variant's own price, not the product's first price", () => {
    const priced = labelProducts([
      { id: "v1", productId: "p1", productName: "قميص", sku: "S-1", category: "قمصان", color: "أسود", size: "M", barcode: "111", sellPrice: 100, stock: 4 },
      { id: "v2", productId: "p1", productName: "قميص", sku: "S-2", category: "قمصان", color: "أسود", size: "XXL", barcode: "112", sellPrice: 130, stock: 2 },
    ]);
    const rows = labelRowsFromCounts(priced, { v1: 2, v2: 1 });
    expect(rows.map((r) => [r.id, r.sellPrice, r.qty])).toEqual([["v1", 100, 2], ["v2", 130, 1]]);
  });
  it("never queues a variant without a barcode", () => {
    const rows = labelRowsFromCounts(labelProducts(stock), { v1: 1, v3: 5 });
    expect(rows.map((r) => r.id)).toEqual(["v1"]);
  });
});
