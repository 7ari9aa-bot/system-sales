import { describe, expect, it } from "vitest";
import { buildVariantMatrix } from "./variantMatrix";

// The matrix is the products page's answer to "which sizes of the beige
// are left": colour rows × size columns, pieces per cell. These tests
// pin the grouping rules so a spelling or ordering change cannot quietly
// move stock into the wrong cell.
const v = (over) => ({
  id: Math.random().toString(36).slice(2),
  sku: "",
  price: "100.00",
  stock: 0,
  is_active: true,
  option_values: {},
  ...over,
});

describe("buildVariantMatrix", () => {
  it("groups colour × size with pieces, price and totals", () => {
    const m = buildVariantMatrix([
      v({ sku: "A1", stock: 3, price: "250.00", option_values: { "اللون": "بيج", "المقاس": "M" } }),
      v({ sku: "A2", stock: 0, price: "250.00", option_values: { "اللون": "بيج", "المقاس": "L" } }),
      v({ sku: "A3", stock: 5, price: "270.00", option_values: { "اللون": "أسود", "المقاس": "M" } }),
    ]);
    expect(m.sizes).toEqual(["M", "L"]);
    expect(m.rows.map((r) => r.colour)).toEqual(["بيج", "أسود"]);
    expect(m.rows[0].cells[0]).toMatchObject({ stock: 3, priceFrom: 250, priceTo: 250, inactive: false });
    expect(m.rows[0].cells[1].stock).toBe(0);
    // أسود has no L: a missing combination is null, never a fake zero.
    expect(m.rows[1].cells[1]).toBeNull();
    expect(m.rows[0].stock).toBe(3);
    expect(m.stock).toBe(8);
    expect(m.variantCount).toBe(3);
  });

  it("reads every axis spelling the shop may have written", () => {
    const m = buildVariantMatrix([
      v({ stock: 1, option_values: { color: "أحمر", size: "S" } }),
      v({ stock: 2, option_values: { Colour: "أحمر", Size: "M" } }),
      v({ stock: 4, option_values: { "لون": "أحمر", "مقاس": "L" } }),
    ]);
    expect(m.rows).toHaveLength(1);
    expect(m.rows[0].colour).toBe("أحمر");
    expect(m.sizes).toEqual(["S", "M", "L"]);
    expect(m.stock).toBe(7);
  });

  it("orders sizes in shop order, not alphabetically or by arrival", () => {
    const m = buildVariantMatrix(
      ["XL", "42", "M", "XS", "40", "L", "S"].map((size) =>
        v({ stock: 1, option_values: { "اللون": "بيج", "المقاس": size } }),
      ),
    );
    expect(m.sizes).toEqual(["XS", "S", "M", "L", "XL", "40", "42"]);
  });

  it("keeps third-axis variants in one cell without collapsing them", () => {
    const m = buildVariantMatrix([
      v({ sku: "B1", stock: 2, price: "100.00", option_values: { "اللون": "بيج", "المقاس": "M", "الطول": "قصير" } }),
      v({ sku: "B2", stock: 6, price: "120.00", option_values: { "اللون": "بيج", "المقاس": "M", "الطول": "طويل" } }),
    ]);
    const cell = m.rows[0].cells[0];
    expect(cell.stock).toBe(8);
    expect(cell.priceFrom).toBe(100);
    expect(cell.priceTo).toBe(120);
    expect(cell.variants.map((x) => x.third)).toEqual(["قصير", "طويل"]);
    expect(m.thirdAxes).toEqual(["الطول"]);
  });

  it("flags a cell inactive only when every variant in it is inactive", () => {
    const m = buildVariantMatrix([
      v({ stock: 1, is_active: false, option_values: { "اللون": "بيج", "المقاس": "M" } }),
      v({ stock: 1, is_active: false, option_values: { "اللون": "بيج", "المقاس": "L" } }),
      v({ stock: 1, is_active: true, option_values: { "اللون": "بيج", "المقاس": "L" } }),
    ]);
    expect(m.rows[0].cells[0].inactive).toBe(true);
    expect(m.rows[0].cells[1].inactive).toBe(false);
  });

  it("keeps one-colour / one-size models as a single honest cell", () => {
    const m = buildVariantMatrix([v({ sku: "C1", stock: 9 })]);
    expect(m.sizes).toEqual([""]);
    expect(m.rows).toHaveLength(1);
    expect(m.rows[0].colour).toBe("");
    expect(m.rows[0].cells[0].stock).toBe(9);
  });

  it("survives empty and malformed input", () => {
    expect(buildVariantMatrix([])).toMatchObject({ sizes: [], rows: [], variantCount: 0, stock: 0 });
    expect(buildVariantMatrix(undefined).rows).toEqual([]);
    const m = buildVariantMatrix([v({ stock: "x", price: "y", option_values: null })]);
    expect(m.rows[0].cells[0]).toMatchObject({ stock: 0, priceFrom: null, priceTo: null });
  });
});
