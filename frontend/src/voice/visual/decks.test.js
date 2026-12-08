/** Visual deck adapters: real rows in, honest cards out — no invented numbers. */
import { describe, expect, it, vi } from "vitest";

import {
  expenseCards,
  filterCards,
  formatMoney,
  loadDeck,
  localDateString,
  productCards,
  reportCards,
  reportRange,
  supplierCards,
} from "./decks";

describe("productCards", () => {
  const products = [
    {
      id: "p1",
      title: "فستان صيفي",
      status: "active",
      images: [{ url: "https://img.example/dress.jpg" }],
      variants: [
        { id: "v1", price: "450.00", is_active: true },
        { id: "v2", price: "399.50", is_active: true },
        { id: "v3", price: "10.00", is_active: false },
      ],
    },
    { id: "p2", title: "بلوزة", status: "active", images: [], variants: [] },
  ];
  const balances = [
    { variant_id: "v1", on_hand: 30, reserved: 5 },
    { variant_id: "v1", on_hand: 10, reserved: 20 }, // clamped at 0, never negative
    { variant_id: "v2", on_hand: 75, reserved: 0 },
    { variant_id: "other", on_hand: 999, reserved: 0 },
  ];

  it("stock is available pieces across variants; price is the cheapest active variant", () => {
    const [dress] = productCards(products, balances);
    expect(dress.sub).toBe("فاضل 100");
    expect(dress.value).toBe("399.50 ج.م");
    expect(dress.imageUrl).toBe("https://img.example/dress.jpg");
  });

  it("stock state bands the badge: comfortable, nearly gone, gone", () => {
    const mk = (id, onHand) => ({
      product: { id, title: id, images: [], variants: [{ id: `v-${id}`, price: "10.00", is_active: true }] },
      balance: { variant_id: `v-${id}`, on_hand: onHand, reserved: 0 },
    });
    const rows = [mk("a", 18), mk("b", 5), mk("c", 1), mk("d", 0)];
    const cards = productCards(
      rows.map((r) => r.product),
      rows.map((r) => r.balance),
    );
    expect(cards.map((c) => [c.stock, c.stockState])).toEqual([
      [18, "ok"],
      [5, "low"],
      [1, "low"],
      [0, "out"],
    ]);
  });

  it("a product with no variants or image says so instead of faking a price", () => {
    const [, blouse] = productCards(products, balances);
    expect(blouse.value).toBe("—");
    expect(blouse.sub).toBe("فاضل 0");
    expect(blouse.imageUrl).toBeNull();
  });
});

describe("reportCards", () => {
  const today = new Date(2026, 11, 8);
  const rows = [
    { date: "2026-12-08", invoices: 4, pieces: 9, gross: "2000.00", discount: "0.00", returns_count: 1, returns: "100.00", net: "1900.00" },
    { date: "2026-12-07", invoices: 6, pieces: 11, gross: "3000.10", discount: "0.00", returns_count: 0, returns: "0.00", net: "3000.10" },
    { date: "2026-11-20", invoices: 1, pieces: 2, gross: "0.20", discount: "0.00", returns_count: 2, returns: "50.25", net: "0.20" },
  ];

  it("sums money in minor units — 1900 + 3000.10 + 0.20 is exact", () => {
    const cards = reportCards(rows, { today });
    expect(cards.map((c) => c.id)).toEqual([
      "sales_today",
      "sales_30d",
      "invoices_30d",
      "returns_30d",
      "pieces_30d",
    ]);
    expect(cards[0].value).toBe("1,900.00 ج.م");
    expect(cards[1].value).toBe("4,900.30 ج.م");
    expect(cards[2].value).toBe("11");
    expect(cards[3].value).toBe("150.25 ج.م");
    expect(cards[4].value).toBe("22");
  });

  it("today with no sales row is an honest zero", () => {
    const cards = reportCards(rows.slice(1), { today });
    expect(cards[0].value).toBe("0.00 ج.م");
  });

  it("the window is the last 30 local days including today", () => {
    expect(reportRange(today)).toEqual({ since: "2026-11-09", until: "2026-12-08" });
    expect(localDateString(today)).toBe("2026-12-08");
  });
});

describe("expenseCards", () => {
  it("voided expenses never reach a card; category and date ride along", () => {
    const cards = expenseCards(
      [
        { id: "e1", number: "EXP-1", expense_date: "2026-12-01", category_id: "c1", description: "إيجار المحل", amount: "5000.00", payment_method: "cash", status: "posted" },
        { id: "e2", number: "EXP-2", expense_date: "2026-12-02", category_id: "c1", description: "غلطة", amount: "10.00", payment_method: "cash", status: "voided" },
      ],
      [{ id: "c1", name: "إيجارات" }],
    );
    expect(cards).toHaveLength(1);
    expect(cards[0]).toMatchObject({
      id: "e1",
      title: "إيجار المحل",
      value: "5,000.00 ج.م",
      sub: "إيجارات • 2026-12-01",
    });
  });
});

describe("supplierCards", () => {
  it("positive balance is owed; negative is credit in the shop's favour", () => {
    const cards = supplierCards([
      { id: "s1", name: "أبو علي", company: "للملابس", city: "القاهرة", status: "active", statement: { balance: "12500.00" } },
      { id: "s2", name: "الحاج محمود", company: "", city: "المنصورة", status: "active", statement: { balance: "-300.00" } },
    ]);
    expect(cards[0]).toMatchObject({ value: "12,500.00 ج.م", valueLabel: "المستحق", sub: "للملابس • القاهرة" });
    expect(cards[1]).toMatchObject({ value: "-300.00 ج.م", valueLabel: "رصيد لصالح المحل" });
  });
});

describe("filterCards + formatMoney", () => {
  it("search matches what the card says, case-insensitively", () => {
    const cards = supplierCards([
      { id: "s1", name: "Abu Ali", company: "", city: "Cairo", statement: { balance: "1.00" } },
      { id: "s2", name: "محمود", company: "", city: "المنصورة", statement: { balance: "1.00" } },
    ]);
    expect(filterCards(cards, "cairo").map((c) => c.id)).toEqual(["s1"]);
    expect(filterCards(cards, "")).toHaveLength(2);
    expect(filterCards(cards, "مش موجود")).toHaveLength(0);
  });

  it("unreadable money is a dash, not a zero", () => {
    expect(formatMoney("مش رقم")).toBe("—");
    expect(formatMoney(null)).toBe("—");
    expect(formatMoney("0.10")).toBe("0.10 ج.م");
  });
});

describe("loadDeck", () => {
  it("products hits the real endpoints and joins stock", async () => {
    const apiFn = vi.fn(async (path) =>
      path.startsWith("/products")
        ? [{ id: "p1", title: "تيشيرت", images: [], variants: [{ id: "v1", price: "200.00", is_active: true }] }]
        : [{ variant_id: "v1", on_hand: 7, reserved: 2 }],
    );
    const cards = await loadDeck("products", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/products?limit=100");
    expect(apiFn).toHaveBeenCalledWith("/inventory/balances?limit=500");
    expect(cards[0].sub).toBe("فاضل 5");
  });

  it("reports asks for the last 30 days ending today", async () => {
    const apiFn = vi.fn(async () => []);
    await loadDeck("reports", { apiFn, today: new Date(2026, 11, 8) });
    expect(apiFn).toHaveBeenCalledWith("/pos/reports/sales?since=2026-11-09&until=2026-12-08");
  });

  it("expenses and suppliers use their real endpoints", async () => {
    const apiFn = vi.fn(async () => []);
    await loadDeck("expenses", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/expenses?limit=100");
    expect(apiFn).toHaveBeenCalledWith("/expenses/categories");
    await loadDeck("suppliers", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/suppliers");
  });
});
