/** Visual deck adapters: real rows in, honest cards out — no invented numbers. */
import { describe, expect, it, vi } from "vitest";

import {
  customerPhotoCards,
  expenseCards,
  filterCards,
  formatMoney,
  loadDeck,
  localDateString,
  productCards,
  reportCards,
  reportRange,
  supplierCards,
  uploadPhoto,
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
    expect(dress.sub).toBe("المتبقي 100");
    expect(dress.value).toBe("\u2068399.50 ج.م\u2069");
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

  it("colours and sizes come from the active variants' option_values, de-duplicated", () => {
    const [card] = productCards(
      [
        {
          id: "p9",
          title: "قميص",
          images: [],
          variants: [
            { id: "a", price: "100.00", is_active: true, option_values: { "اللون": "أحمر", "المقاس": "M" } },
            { id: "b", price: "100.00", is_active: true, option_values: { color: "أحمر", size: "L" } },
            { id: "c", price: "100.00", is_active: true, option_values: { color: "كحلي", size: "M" } },
            { id: "d", price: "100.00", is_active: false, option_values: { color: "وردي", size: "XXL" } },
          ],
        },
      ],
      [],
    );
    expect(card.colors).toEqual([
      { name: "أحمر", hex: "#B91C1C" },
      { name: "كحلي", hex: "#1E3A8A" },
    ]);
    expect(card.sizes).toEqual(["M", "L"]);
    // Search finds the product by its colour/size too.
    expect(filterCards([card], "كحلي")).toHaveLength(1);
    expect(filterCards([card], "وردي")).toHaveLength(0);
  });

  it("a product with no variants or image says so instead of faking a price", () => {
    const [, blouse] = productCards(products, balances);
    expect(blouse.value).toBe("—");
    expect(blouse.sub).toBe("المتبقي 0");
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
    expect(cards[0].value).toBe("\u20681,900.00 ج.م\u2069");
    expect(cards[1].value).toBe("\u20684,900.30 ج.م\u2069");
    expect(cards[2].value).toBe("11");
    expect(cards[3].value).toBe("\u2068150.25 ج.م\u2069");
    expect(cards[4].value).toBe("22");
  });

  it("today with no sales row is an honest zero", () => {
    const cards = reportCards(rows.slice(1), { today });
    expect(cards[0].value).toBe("\u20680.00 ج.م\u2069");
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
      value: "\u20685,000.00 ج.م\u2069",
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
    expect(cards[0]).toMatchObject({ value: "\u206812,500.00 ج.م\u2069", valueLabel: "المستحق", sub: "للملابس • القاهرة" });
    expect(cards[1]).toMatchObject({ value: "\u2068-300.00 ج.م\u2069", valueLabel: "رصيد لصالح المحل" });
  });
});

describe("customerPhotoCards", () => {
  const rows = [
    {
      id: "ph1",
      image_url: "https://img.example/model.jpg",
      customer_name: "منى",
      channel: "whatsapp",
      body: "الموديل ده عندكم منه مقاس كبير؟",
      created_at: "2026-12-07T18:30:00Z",
      conversation_id: "conv1",
    },
    { id: "ph2", image_url: "", customer_name: "بلا صورة", channel: "instagram", body: "", created_at: "2026-12-07" },
    { id: "ph3", image_url: "https://img.example/x.jpg", customer_name: "", channel: "telegram", body: "", created_at: "2026-12-06T10:00:00Z" },
  ];

  it("image card with customer, channel/date and the message snippet; imageless rows drop", () => {
    const cards = customerPhotoCards(rows);
    expect(cards).toHaveLength(2);
    expect(cards[0]).toMatchObject({
      id: "ph1",
      title: "منى",
      sub: "واتساب • 2026-12-07",
      body: "الموديل ده عندكم منه مقاس كبير؟",
      imageUrl: "https://img.example/model.jpg",
      conversationId: "conv1",
    });
    expect(cards[1].title).toBe("صورة عميل");
    expect(cards[1].sub).toBe("تيليجرام • 2026-12-06");
  });

  it("search matches customer name and message body", () => {
    const cards = customerPhotoCards(rows);
    expect(filterCards(cards, "منى").map((c) => c.id)).toEqual(["ph1"]);
    expect(filterCards(cards, "مقاس كبير").map((c) => c.id)).toEqual(["ph1"]);
  });
});

describe("uploadPhoto", () => {
  it("posts the raw bytes with the image content type and cards the confirmed photo", async () => {
    const file = { type: "image/png", size: 1234 };
    const apiFn = vi.fn(async () => ({ id: "up1", image_url: "https://img.example/up.jpg" }));
    const card = await uploadPhoto(file, { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/voice/visual/photo", {
      method: "POST",
      body: file,
      rawBody: true,
      contentType: "image/png",
    });
    expect(card).toMatchObject({ id: "up1", title: "صورة من عندي", imageUrl: "https://img.example/up.jpg" });
  });

  it("a response without id/image_url is a failure, never a fake card", async () => {
    await expect(uploadPhoto({ type: "image/jpeg" }, { apiFn: async () => ({}) })).rejects.toThrow();
    await expect(
      uploadPhoto({ type: "image/jpeg" }, { apiFn: async () => { throw new Error("down"); } }),
    ).rejects.toThrow("down");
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
    expect(formatMoney("0.10")).toBe("\u20680.10 ج.م\u2069");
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
    expect(apiFn).toHaveBeenCalledWith("/products?limit=100&offset=0");
    expect(apiFn).toHaveBeenCalledWith("/inventory/balances?limit=500&offset=0");
    expect(cards[0].sub).toBe("المتبقي 5");
  });

  it("reports asks for the last 30 days ending today", async () => {
    const apiFn = vi.fn(async () => []);
    await loadDeck("reports", { apiFn, today: new Date(2026, 11, 8) });
    expect(apiFn).toHaveBeenCalledWith("/pos/reports/sales?since=2026-11-09&until=2026-12-08");
  });

  it("expenses and suppliers use their real endpoints", async () => {
    const apiFn = vi.fn(async () => []);
    await loadDeck("expenses", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/expenses?limit=100&offset=0");
    expect(apiFn).toHaveBeenCalledWith("/expenses/categories");
    await loadDeck("suppliers", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/suppliers");
  });

  it("customer_photos hits the visual endpoint; photo has no loader", async () => {
    const apiFn = vi.fn(async () => [
      { id: "ph1", image_url: "https://img.example/m.jpg", customer_name: "منى", channel: "whatsapp", body: "", created_at: "2026-12-07" },
    ]);
    const cards = await loadDeck("customer_photos", { apiFn });
    expect(apiFn).toHaveBeenCalledWith("/voice/visual/customer-photos?limit=30");
    expect(cards[0].id).toBe("ph1");
    expect(await loadDeck("photo", { apiFn })).toEqual([]);
  });
});
