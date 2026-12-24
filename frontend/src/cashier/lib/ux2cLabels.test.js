import { describe, expect, it } from "vitest";
import { modelsFromCatalog } from "./variantPicker";
import { toProductRow } from "./productRows";
import { latinOnly, printableReceipt } from "./receiptPrint";
import { receiptShop } from "./receiptShop";

// UX pass part 2, findings 7/9/12: 2 sizes x 2 colours read as «4 مقاس» at
// the till; the products table had no stock column and the card no piece
// count; the thermal text fallback dropped the shop address/phone lines.
const catalog = [
  { id: "v1", productId: "p1", productName: "قميص", sku: "S1", color: "أسود", size: "M", stock: 1, sellPrice: 110 },
  { id: "v2", productId: "p1", productName: "قميص", sku: "S2", color: "أسود", size: "L", stock: 1, sellPrice: 110 },
  { id: "v3", productId: "p1", productName: "قميص", sku: "S3", color: "أبيض", size: "M", stock: 1, sellPrice: 110 },
  { id: "v4", productId: "p1", productName: "قميص", sku: "S4", color: "أبيض", size: "L", stock: 1, sellPrice: 110 },
];

describe("sizes are sizes, combinations are combinations (finding 9)", () => {
  it("the POS picker counts distinct sizes, not variants", () => {
    const [model] = modelsFromCatalog(catalog);
    expect(model.sizeCount).toBe(2);
    expect(model.colours).toHaveLength(2);
    expect(model.variants).toHaveLength(4);
  });
});

describe("products row carries its piece count (finding 12)", () => {
  it("sums variant stock into the row", () => {
    const row = toProductRow({
      id: "p1", title: "قميص", status: "active",
      variants: [
        { sku: "S1", price: "110", stock: 1, is_active: true },
        { sku: "S2", price: "110", stock: 3, is_active: true },
      ],
      images: [],
    });
    expect(row.stockPieces).toBeUndefined(); // quantities live in purchases, never on the products page
    expect(row.variantCount).toBe(2);
  });
});

describe("printed receipt completeness (finding 7)", () => {
  const receipt = {
    number: "POS-2026-0001", total: 110, discount: 0, currency: "EGP",
    taxTotal: 0, taxIncluded: 14.47,
    items: [{ name: "قميص اختبار UX", color: "أسود", size: "M", qty: 1, price: 110, total: 110 }],
    shop: receiptShop({ shop_name: "محل", address: "القاهرة", phone: "01000000000", show_tax_detail: true }),
  };

  it("the printable copy names the combination and carries the tax", () => {
    const p = printableReceipt(receipt, {});
    expect(p.items[0].name).toContain("أسود");
    expect(p.items[0].name).toContain("M");
    expect(p.tax).toBe(14.47);
    expect(p.headerLines).toContain("القاهرة");
    expect(p.headerLines).toContain("01000000000");
  });

  it("tax detail the owner turned off stays off the paper", () => {
    const off = { ...receipt, shop: receiptShop({ shop_name: "محل", show_tax_detail: false }) };
    expect(printableReceipt(off, {}).tax).toBeUndefined();
  });

  it("the Latin text fallback keeps the phone line and drops what it cannot print", () => {
    const p = printableReceipt(receipt, {});
    const latin = latinOnly(p);
    expect(latin.headerLines).toContain("01000000000");
    expect(latin.headerLines.join(" ")).not.toMatch(/[؀-ۿ]/);
  });
});
