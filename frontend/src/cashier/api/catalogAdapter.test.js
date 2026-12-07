import { describe, expect, it } from "vitest";
import { available, buildCatalog, optionAxis, optionAxis3, searchCatalog, variantFromApi } from "./catalogAdapter";

const products = [
  {
    id: "p1",
    title: "قميص قطن",
    status: "active",
    images: [{ url: "https://img/x.png" }],
    variants: [
      { id: "v1", sku: "SH-RED-M", title: "M", price: "25.00", is_active: true, option_values: { color: "أحمر", size: "M" } },
      { id: "v2", sku: "SH-BLU-L", title: "L", price: "27.50", is_active: true, option_values: { color: "أزرق", size: "L" } },
      { id: "v3", sku: "SH-OFF", title: "XL", price: "30.00", is_active: false, option_values: {} },
    ],
  },
  { id: "p2", title: "حذاء", status: "archived", variants: [{ id: "v9", sku: "SHOE", title: "42", price: "99.00", is_active: true, option_values: {} }] },
  { id: "p3", title: "حزام", status: "active", variants: [{ id: "v7", sku: "BELT-1", title: "Default", price: "10.00", is_active: true, option_values: {} }] },
];
const balances = [
  { variant_id: "v1", on_hand: 8, reserved: 3 },
  { variant_id: "v1", on_hand: 2, reserved: 0 }, // a second warehouse row for the same variant
  { variant_id: "v2", on_hand: 0, reserved: 0 },
];

describe("available", () => {
  it("is on_hand minus reserved, summed across warehouses, never negative", () => {
    expect(available(balances, "v1")).toBe(7);
    expect(available([{ variant_id: "x", on_hand: 1, reserved: 5 }], "x")).toBe(0);
    expect(available(balances, "nope")).toBe(0);
  });
});

describe("optionAxis", () => {
  it("reads the Arabic axis names the variant matrix writes", () => {
    expect(optionAxis({ المقاس: "S", اللون: "أسود" })).toEqual({ color: "أسود", size: "S" });
    expect(optionAxis({ لون: "أبيض", مقاس: "M" })).toEqual({ color: "أبيض", size: "M" });
  });
  it("reads the English keys the product form posts, and prefers the first non-empty spelling", () => {
    expect(optionAxis({ color: "red", size: "L" })).toEqual({ color: "red", size: "L" });
    expect(optionAxis({ colour: "blue", Size: "XL" })).toEqual({ color: "blue", size: "XL" });
    expect(optionAxis({ color: "", colour: "green", size: " " })).toEqual({ color: "green", size: "" });
  });
  it("reads the Arabic axis first when a variant carries both spellings, like the backend", () => {
    expect(optionAxis({ المقاس: "S", size: "L" })).toEqual({ color: "", size: "S" });
    expect(optionAxis({ اللون: "أسود", color: "red" })).toEqual({ color: "أسود", size: "" });
    expect(optionAxis({ المقاس: "S", مقاس: "M" })).toEqual({ color: "", size: "S" });
  });
  it("reads upper-case English keys and keys with stray whitespace from imports", () => {
    expect(optionAxis({ COLOR: "red", SIZE: "XL" })).toEqual({ color: "red", size: "XL" });
    expect(optionAxis({ COLOUR: "blue", size: "L" })).toEqual({ color: "blue", size: "L" });
    expect(optionAxis({ " color ": "red", " size ": "L" })).toEqual({ color: "red", size: "L" });
  });
  it("never returns undefined for missing or non-object options", () => {
    expect(optionAxis(null)).toEqual({ color: "", size: "" });
    expect(optionAxis({})).toEqual({ color: "", size: "" });
  });
});

describe("variantFromApi", () => {
  it("keeps price as exact money and reads color/size from option_values", () => {
    const v = variantFromApi(products[0], products[0].variants[0], balances);
    expect(v).toMatchObject({ id: "v1", sku: "SH-RED-M", productName: "قميص قطن", color: "أحمر", size: "M", stock: 7, sellPrice: 25 });
  });
  it("reads a matrix variant's Arabic keys instead of showing its colour as the size", () => {
    const v = variantFromApi(products[0], { id: "v8", sku: "SH-BLK-S", title: "S", price: "25.00", is_active: true, option_values: { المقاس: "S", اللون: "أسود" } }, balances);
    expect(v).toMatchObject({ color: "أسود", size: "S" });
  });
  it("a variant without options falls back to its title, never undefined text", () => {
    const v = variantFromApi(products[2], products[2].variants[0], []);
    expect(v.size).toBe("Default");
    expect(v.color).toBe("");
    expect(v.stock).toBe(0);
  });
});

describe("buildCatalog", () => {
  it("lists only sellable variants: active product AND active variant", () => {
    const ids = buildCatalog(products, balances).map((v) => v.id);
    expect(ids).toEqual(["v1", "v2", "v7"]); // v3 inactive variant, v9 archived product
  });
});

describe("searchCatalog", () => {
  const cat = buildCatalog(products, balances);
  it("matches by name, sku and colour, case-insensitively", () => {
    expect(searchCatalog(cat, "قميص").map((v) => v.id)).toEqual(["v1", "v2"]);
    expect(searchCatalog(cat, "belt").map((v) => v.id)).toEqual(["v7"]);
    expect(searchCatalog(cat, "أزرق").map((v) => v.id)).toEqual(["v2"]);
  });
  it("empty query returns nothing, and limit is respected", () => {
    expect(searchCatalog(cat, "  ")).toEqual([]);
    expect(searchCatalog(cat, "قميص", 1)).toHaveLength(1);
  });
  it("finds the item however the cashier spells it (hamza, taa marbuta, tashkeel)", () => {
    expect(searchCatalog(cat, "احمر").map((v) => v.id)).toEqual(["v1"]); // typed ا for أ
    expect(searchCatalog(cat, "ازرق").map((v) => v.id)).toEqual(["v2"]);
    expect(searchCatalog(cat, "قَميص").map((v) => v.id)).toEqual(["v1", "v2"]); // tashkeel typed
  });
  it("a word that is not in the catalogue still finds nothing", () => {
    expect(searchCatalog(cat, "اخضر")).toEqual([]);
  });
});

describe("optionAxis3 (G12 third axis)", () => {
  it("reads the merchant-named axis that is neither size nor colour", () => {
    expect(optionAxis3({ المقاس: "M", اللون: "أسود", الطول: "32" })).toEqual({
      color: "أسود",
      size: "M",
      third: "32",
      thirdAxis: "الطول",
    });
    expect(optionAxis3({ color: "red", size: "L", fit: "slim" })).toEqual({
      color: "red",
      size: "L",
      third: "slim",
      thirdAxis: "fit",
    });
  });
  it("is empty on a two-axis variant", () => {
    expect(optionAxis3({ المقاس: "M", اللون: "أسود" })).toEqual({
      color: "أسود",
      size: "M",
      third: "",
      thirdAxis: "",
    });
    expect(optionAxis3({})).toEqual({ color: "", size: "", third: "", thirdAxis: "" });
  });
  it("carries the third axis into the POS variant shape", () => {
    const v = variantFromApi(
      { id: "p1", title: "بنطلون", images: [] },
      { id: "v1", sku: "PN-1", option_values: { المقاس: "M", اللون: "أسود", الطول: "32" }, price: "300.00", is_active: true },
      []
    );
    expect(v.third).toBe("32");
    expect(v.thirdAxis).toBe("الطول");
  });
});
