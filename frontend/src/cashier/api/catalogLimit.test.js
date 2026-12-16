import { beforeEach, describe, expect, it, vi } from "vitest";

let balanceRows = [];
let productRows = [];
let sessionRows = [];
let stockRows = [];
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async (path) => {
    if (path.startsWith("/inventory/balances")) {
      const q = new URLSearchParams(path.split("?")[1]);
      const off = Number(q.get("offset") ?? 0);
      const lim = Number(q.get("limit") ?? 200);
      // The real server caps the page at 500 (Query(le=500)): a bigger page answers 422,
      // so a client that asks for one big page can never load the catalog at all.
      if (lim > 500) {
        const err = new Error("Request Validation Error: limit must be less than or equal to 500");
        err.status = 422;
        throw err;
      }
      return balanceRows.slice(off, off + lim);
    }
    if (path.startsWith("/products")) {
      const q = new URLSearchParams(path.split("?")[1]);
      const off = Number(q.get("offset") ?? 0);
      const lim = Number(q.get("limit") ?? productRows.length);
      return productRows.slice(off, off + lim);
    }
    if (path.startsWith("/pos/stock")) {
      const q = new URLSearchParams(path.split("?")[1]);
      const off = Number(q.get("offset") ?? 0);
      const lim = Number(q.get("limit") ?? 1000);
      return stockRows.slice(off, off + lim);
    }
    if (path.includes("/items")) {
      const q = new URLSearchParams(path.split("?")[1]);
      const off = Number(q.get("offset") ?? 0);
      const lim = Number(q.get("limit") ?? 60);
      return { items: sessionRows.slice(off, off + lim), total: sessionRows.length };
    }
    return {};
  }),
}));

import { fetchCatalog, fetchSessionCatalog } from "./usePosSale";
import { searchCatalog } from "./catalogAdapter";
import { addLine } from "./purchasingAdapter";
import { modelsFromCatalog } from "@/cashier/lib/variantPicker";
import { api } from "@/lib/api";

beforeEach(() => {
  balanceRows = [];
  productRows = [];
  sessionRows = [];
  api.mockClear();
});

describe("stock list truncation must never be silent", () => {
  it("loads normally when the list is smaller than the limit", async () => {
    balanceRows = Array.from({ length: 300 }, (_, i) => ({ variant_id: `v${i}`, on_hand: 1, reserved: 0 }));
    await expect(fetchCatalog()).resolves.toEqual([]);
  });
  it("loads against the real server cap: balances are walked 500 rows at a time", async () => {
    // The server answers 422 to limit=5000, so one big page can never load the catalog.
    balanceRows = Array.from({ length: 300 }, (_, i) => ({ variant_id: `v${i}`, on_hand: 1, reserved: 0 }));
    await expect(fetchCatalog()).resolves.toEqual([]);
    expect(
      api.mock.calls.filter(([p]) => String(p).startsWith("/inventory/balances")).map(([p]) => p),
    ).toEqual(["/inventory/balances?limit=500&offset=0"]);
  });
  it("walks every balances page: 1,300 rows are all read, none silently cut", async () => {
    balanceRows = Array.from({ length: 1300 }, (_, i) => ({ variant_id: `v${i}`, on_hand: 2, reserved: 0 }));
    productRows = [product(0), product(1), product(2)];
    const out = await fetchCatalog();
    expect(out).toHaveLength(3);
    expect(out.map((v) => v.stock)).toEqual([2, 2, 2]);
    expect(
      api.mock.calls.filter(([p]) => String(p).startsWith("/inventory/balances")).map(([p]) => p),
    ).toEqual([
      "/inventory/balances?limit=500&offset=0",
      "/inventory/balances?limit=500&offset=500",
      "/inventory/balances?limit=500&offset=1000",
    ]);
  });
});

const product = (i) => ({
  id: `p${i}`,
  title: `Item ${i}`,
  status: "active",
  images: [],
  variants: [{ id: `v${i}`, sku: `S${i}`, barcode: `B${i}`, price: "10.00", is_active: true, option_values: {} }],
});
const sessionItem = (i) => ({ variant_id: `v${i}`, available: 3, unit_price: "12.50" });

describe("the sales screen does not depend on the shop-wide balances", () => {
  it("sells normally when the shop-wide balance list is far past its cap", async () => {
    // 6,000 balance rows would make fetchCatalog() refuse; the sales screen must not even ask.
    balanceRows = Array.from({ length: 6000 }, (_, i) => ({ variant_id: `x${i}`, on_hand: 1, reserved: 0 }));
    productRows = [product(1), product(2)];
    sessionRows = [sessionItem(1), sessionItem(2)];
    const out = await fetchSessionCatalog("s1");
    expect(out.map((v) => v.id)).toEqual(["v1", "v2"]);
    expect(out[0]).toMatchObject({ stock: 3, sellPrice: 12.5, barcode: "B1" }); // the till's own figures
    expect(api.mock.calls.some(([p]) => String(p).startsWith("/inventory/balances"))).toBe(false);
  });

  it("walks every product page: a shop past 500 products loses none of them", async () => {
    productRows = Array.from({ length: 1234 }, (_, i) => product(i));
    sessionRows = [sessionItem(0), sessionItem(700), sessionItem(1233)];
    const out = await fetchSessionCatalog("s1");
    expect(out.map((v) => v.id)).toEqual(["v0", "v700", "v1233"]);
  });
});

describe("the barcode comes from the stock view, because the product list has none", () => {
  it("a scanned code can be matched: the catalog variant carries the stock row's barcode", async () => {
    productRows = [product(1), product(2)];
    sessionRows = [sessionItem(1), sessionItem(2)];
    stockRows = [
      { variant_id: "v1", barcode: "6001" },
      { variant_id: "v2", barcode: " 6002 " },
    ];
    const out = await fetchSessionCatalog("s1");
    expect(out.map((v) => v.barcode)).toEqual(["6001", "6002"]);
  });
  it("a variant the stock view has no barcode for keeps whatever the product list said", async () => {
    productRows = [product(1)];
    sessionRows = [sessionItem(1)];
    stockRows = [{ variant_id: "v1", barcode: null }];
    const out = await fetchSessionCatalog("s1");
    expect(out[0].barcode).toBe("B1");
  });
  it("walks every stock page: 2,300 rows lose no barcode", async () => {
    productRows = [product(0), product(2299)];
    sessionRows = [sessionItem(0), sessionItem(2299)];
    stockRows = Array.from({ length: 2300 }, (_, i) => ({ variant_id: `v${i}`, barcode: `BC${i}` }));
    const out = await fetchSessionCatalog("s1");
    expect(out.map((v) => v.barcode)).toEqual(["BC0", "BC2299"]);
  });
});

describe("the shop-wide catalog (purchases, suppliers, supplier returns) also carries barcodes", () => {
  it("a scanned code can be matched against it", async () => {
    productRows = [product(1), product(2)];
    stockRows = [
      { variant_id: "v1", barcode: "7001" },
      { variant_id: "v2", barcode: "7002" },
    ];
    const out = await fetchCatalog();
    expect(out.map((v) => v.barcode)).toEqual(["7001", "7002"]);
  });
});

describe("the shop-wide catalog is not cut at 500 products", () => {
  it("a product past the 500th is still found by the purchases/suppliers screens", async () => {
    productRows = Array.from({ length: 1300 }, (_, i) => product(i));
    stockRows = [];
    const out = await fetchCatalog();
    expect(out).toHaveLength(1300);
    expect(out.at(-1).id).toBe("v1299");
  });
});

/** The product the UX round-2 pass created live: 4 variants, barcode on the stock view only. */
const liveProduct = () => ({
  id: "p-live",
  title: "تيشيرت اختبار لونا",
  status: "active",
  images: [],
  variants: [
    { id: "v-bm", sku: "SKU-0001-0101", barcode: null, price: "450.00", is_active: true, option_values: { اللون: "أسود", المقاس: "M" } },
    { id: "v-bl", sku: "SKU-0001-0102", barcode: null, price: "450.00", is_active: true, option_values: { اللون: "أسود", المقاس: "L" } },
    { id: "v-wm", sku: "SKU-0001-0103", barcode: null, price: "450.00", is_active: true, option_values: { اللون: "أبيض", المقاس: "M" } },
    { id: "v-wl", sku: "SKU-0001-0104", barcode: null, price: "450.00", is_active: true, option_values: { اللون: "أبيض", المقاس: "L" } },
  ],
});

describe("the purchase flow finds the product the POS already sells (UX round 2, N2)", () => {
  beforeEach(() => {
    productRows = [liveProduct()];
    balanceRows = [
      { variant_id: "v-bm", on_hand: 51, reserved: 0 },
      { variant_id: "v-bl", on_hand: 50, reserved: 0 },
      { variant_id: "v-wm", on_hand: 25, reserved: 0 },
      { variant_id: "v-wl", on_hand: 25, reserved: 0 },
    ];
    stockRows = [
      { variant_id: "v-bm", barcode: "6220000000011" },
      { variant_id: "v-bl", barcode: "6220000000012" },
      { variant_id: "v-wm", barcode: "6220000000013" },
      { variant_id: "v-wl", barcode: "6220000000014" },
    ];
  });

  it("the catalog loads: the purchase dialog has the same variants the till sells", async () => {
    const out = await fetchCatalog();
    expect(out).toHaveLength(4);
    expect(out.find((v) => v.id === "v-bm")).toMatchObject({ barcode: "6220000000011", stock: 51 });
  });

  it("search by name, by barcode and by SKU all find the model", async () => {
    const catalog = await fetchCatalog();
    expect(searchCatalog(catalog, "تيشيرت").map((v) => v.id)).toEqual(["v-bm", "v-bl", "v-wm", "v-wl"]);
    expect(searchCatalog(catalog, "6220000000011").map((v) => v.id)).toEqual(["v-bm"]);
    expect(searchCatalog(catalog, "SKU-0001-0101").map((v) => v.id)).toEqual(["v-bm"]);
  });

  it("the size-curve modal finds the model by name and by code", async () => {
    const catalog = await fetchCatalog();
    expect(modelsFromCatalog(catalog, "تيشيرت").map((m) => m.name)).toEqual(["تيشيرت اختبار لونا"]);
    expect(modelsFromCatalog(catalog, "SKU-0001-0101").map((m) => m.name)).toEqual(["تيشيرت اختبار لونا"]);
  });

  it("a found variant can be added as a purchase line", async () => {
    const catalog = await fetchCatalog();
    const [picked] = searchCatalog(catalog, "6220000000011");
    const label = [picked.productName, picked.color, picked.size].filter(Boolean).join(" · ");
    const r = addLine([], { variantId: picked.id, label, qty: "10", unitCost: "250.00" });
    expect(r.ok).toBe(true);
    expect(r.lines).toHaveLength(1);
    expect(r.lines[0]).toMatchObject({ variantId: "v-bm", qty: 10, unitCost: "250.00" });
  });
});
