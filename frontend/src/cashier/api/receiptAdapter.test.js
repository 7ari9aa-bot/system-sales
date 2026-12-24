import { describe, expect, it } from "vitest";
import { receiptFromApi } from "./receiptAdapter";

// A real response from GET /pos/receipts/{id}: cash 32.50 + card 10.00 on a 42.50 order,
// the customer handed over 40.00 cash (so 7.50 change) and 10.00 on the card.
const api = {
  receipt: { id: "r1", number: "POS-20261020-D89DF0", kind: "sale", issued_at: "2026-10-20T09:49:01+00:00", tendered_amount: "40.00", change_amount: "7.50" },
  order: { id: "o1", number: "ORD-1", grand_total: "42.50", discount_total: "7.50", currency: "EGP", fully_returned: false },
  lines: [{ variant_id: "v1", title: "قميص قطن - أبيض / M", sku: "SKU-1", quantity: 2, unit_price: "25.00", total: "50.00", returned_qty: 0 }],
  tenders: [{ method: "cash", amount: "32.50", status: "captured" }, { method: "card", amount: "10.00", status: "captured" }],
};
const ctx = { cashier: "سارة", customerName: "", names: { v1: "قميص قطن" } };

describe("receiptFromApi", () => {
  const r = receiptFromApi(api, ctx);

  it("numbers and totals come from the server record", () => {
    expect(r).toMatchObject({ number: "POS-20261020-D89DF0", orderNumber: "ORD-1", total: 42.5, discount: 7.5, subTotal: 50, pieces: 2, status: "paid", cashier: "سارة" });
  });
  it("paid = what the customer handed over (cash tendered + non-cash); change is the server's", () => {
    expect(r.paid).toBe(50);
    expect(r.change).toBe(7.5);
    expect(+(r.paid - r.change).toFixed(2)).toBe(r.total); // the books balance
  });
  it("a split payment is listed as every method with its amount", () => {
    expect(r.payments).toEqual([
      expect.objectContaining({ method: "cash", label: "نقدي", amount: 32.5 }),
      expect.objectContaining({ method: "card", label: "بطاقة", amount: 10 }),
    ]);
    expect(r.paymentLabel).toBe("نقدي + بطاقة");
  });
  it("lines carry name, sku, qty and the server's price/total", () => {
    expect(r.items).toEqual([expect.objectContaining({ name: "قميص قطن - أبيض / M", code: "SKU-1", qty: 2, price: 25, total: 50, size: "" })]);
  });
  it("no customer name falls back to the cash customer", () => expect(r.customerName).toBe("عميل نقدي"));
  it("a line with no title still prints (falls back to the sku)", () => {
    const noTitle = { ...api, lines: [{ ...api.lines[0], title: null }] };
    expect(receiptFromApi(noTitle, { ...ctx, names: {} }).items[0].name).toBe("SKU-1");
  });
  it("exact payment: paid equals total and change is zero", () => {
    const exact = { ...api, receipt: { ...api.receipt, tendered_amount: "42.50", change_amount: "0.00" }, tenders: [{ method: "cash", amount: "42.50" }] };
    const e = receiptFromApi(exact, ctx);
    expect(e).toMatchObject({ paid: 42.5, change: 0, paymentLabel: "نقدي" });
  });
  it("card-only sale has no cash tendered: paid is the card amount", () => {
    const card = { ...api, receipt: { ...api.receipt, tendered_amount: null, change_amount: null }, tenders: [{ method: "card", amount: "42.50" }] };
    expect(receiptFromApi(card, ctx)).toMatchObject({ paid: 42.5, change: 0 });
  });
  it("a fully returned order is flagged so the screen can say so", () => {
    expect(receiptFromApi({ ...api, order: { ...api.order, fully_returned: true } }, ctx).status).toBe("returned");
  });
});

describe("receipt discounts: line discount vs invoice discount (report example)", () => {
  // A: 100 at 50% off (paid 50). B: 100. Invoice total 150, discount_total 50 is the LINE discount only.
  const mk = (discountTotal, grand) => ({
    receipt: { id: "r1", number: "POS-1", kind: "sale", issued_at: "2026-10-22T10:00:00Z", tendered_amount: null, change_amount: null },
    order: { id: "o1", number: "S-1", grand_total: grand, discount_total: discountTotal, fully_returned: false },
    lines: [
      { variant_id: "A", title: "A", sku: "A", quantity: 1, unit_price: "100.00", discount_pct: "50.00", total: "50.00", returned_qty: 0 },
      { variant_id: "B", title: "B", sku: "B", quantity: 1, unit_price: "100.00", discount_pct: "0.00", total: "100.00", returned_qty: 0 },
    ],
    tenders: [],
  });
  it("sub-total is the gross before any discount (200), not the post-discount lines (150)", () => {
    expect(receiptFromApi(mk("50.00", "150.00")).subTotal).toBe(200);
  });
  it("the item discount (50) is reported as a line discount", () => {
    expect(receiptFromApi(mk("50.00", "150.00")).lineDiscount).toBe(50);
  });
  it("no invoice-level discount is shown when the whole discount came from the item", () => {
    expect(receiptFromApi(mk("50.00", "150.00")).invoiceDiscount).toBe(0);
  });
  it("an extra invoice discount on top is shown separately (65 total = 50 item + 15 invoice)", () => {
    const r = receiptFromApi(mk("65.00", "135.00"));
    expect(r).toMatchObject({ subTotal: 200, lineDiscount: 50, invoiceDiscount: 15, total: 135 });
  });
  it("sub-total - line discount - invoice discount = total, always", () => {
    const r = receiptFromApi(mk("65.00", "135.00"));
    expect(+(r.subTotal - r.lineDiscount - r.invoiceDiscount).toFixed(2)).toBe(r.total);
  });
  it("each printed line shows its own discount amount", () => {
    const [a, b] = receiptFromApi(mk("50.00", "150.00")).items;
    expect([a.discount, b.discount]).toEqual([50, 0]);
  });
  it("an old receipt without discount_pct on its lines still prints (reads as no line discount)", () => {
    const old = mk("20.00", "180.00");
    old.lines = old.lines.map(({ discount_pct, ...rest }) => ({ ...rest, total: rest.unit_price }));
    expect(receiptFromApi(old)).toMatchObject({ subTotal: 200, lineDiscount: 0, invoiceDiscount: 20 });
  });
});

describe("a sale recorded without any payment", () => {
  const free = receiptFromApi({ ...api, receipt: { ...api.receipt, tendered_amount: null, change_amount: "0.00" }, tenders: [] }, ctx);

  it("says so: there is nothing paid to print, and the total is still the invoice total", () => {
    expect(free.hasPayment).toBe(false);
    expect(free.payments).toEqual([]);
    expect(free.total).toBe(42.5);
  });
  it("an old sale that carries tenders still prints its payment", () => {
    expect(receiptFromApi(api, ctx).hasPayment).toBe(true);
  });
});

describe("receiptFromApi invoice note", () => {
  it("shows the note the server kept on the order", () => {
    const r = receiptFromApi({ ...api, order: { ...api.order, note: "هدية" } }, ctx);
    expect(r.note).toBe("هدية");
  });
  it("is empty when the order has none", () => {
    expect(receiptFromApi(api, ctx).note).toBe("");
    expect(receiptFromApi({ ...api, order: { ...api.order, note: null } }, ctx).note).toBe("");
  });

  it("the item name is the server's full title, shown once, never doubled with colour / size", () => {
    const one = receiptFromApi(api, ctx).items[0];
    expect(one.name).toBe("قميص قطن - أبيض / M");
    expect(one.name.match(/قميص قطن/g)).toHaveLength(1);
    expect(one.size).toBe("");
    expect(one.color).toBe("");
  });
  it("a reprint (no live-sale names map) shows the same single title", () => {
    expect(receiptFromApi(api, { cashier: "سارة" }).items[0].name).toBe("قميص قطن - أبيض / M");
  });
});

describe("receiptFromApi: what the owner set for the receipt", () => {
  const shop = { shop_name: "الأمل", address: "القاهرة", phone: "0100", tax_id: "9", paper_mm: 58, show_logo: false, header_text: null, footer_text: "شكراً", copies: 2, show_tax_detail: true, exchange_days: 30 };

  it("carries the shop block the server resolved for this receipt", () => {
    const r = receiptFromApi({ ...api, shop }, ctx);
    expect(r.shop).toMatchObject({ name: "الأمل", address: "القاهرة", paperMm: 58, copies: 2, exchangeDays: 30, footerText: "شكراً" });
  });

  it("an older reply with no shop block still prints, with plain defaults", () => {
    const r = receiptFromApi(api, ctx);
    expect(r.shop).toMatchObject({ name: "", paperMm: 80, copies: 1, exchangeDays: 0 });
  });

  it("keeps the order's own currency code, to be written as its sign", () => {
    expect(receiptFromApi(api, ctx).currency).toBe("EGP");
    expect(receiptFromApi({ ...api, order: { ...api.order, currency: " SAR " } }, ctx).currency).toBe("SAR");
  });

  it("no currency on the order is empty, never a guess", () => {
    for (const currency of [null, undefined, "", "  ", 5]) {
      expect(receiptFromApi({ ...api, order: { ...api.order, currency } }, ctx).currency).toBe("");
    }
  });
});

describe("a credit sale receipt carries the balance", () => {
  const credit = {
    ...api,
    receipt: { ...api.receipt, tendered_amount: "30.00", change_amount: "0.00" },
    order: {
      ...api.order,
      grand_total: "100.00",
      account: { on_account: "70.00", deposit_used: "0.00", customer_balance: "170.00" },
    },
    tenders: [{ method: "cash", amount: "30.00", status: "captured" }],
  };

  it("exposes on-account, deposit and the customer's whole debt", () => {
    expect(receiptFromApi(credit, ctx)).toMatchObject({
      onAccount: 70,
      depositUsed: 0,
      customerBalance: 170,
      paid: 30,
      total: 100,
    });
  });

  it("an older reply without the account block reads as no balance", () => {
    expect(receiptFromApi(api, ctx)).toMatchObject({
      onAccount: 0,
      depositUsed: 0,
      customerBalance: null,
    });
  });
});

describe("return document", () => {
  it("totals the returned lines, not the original sale", () => {
    const r = receiptFromApi({
      receipt: { id: "r1", number: "POS-RET-1", kind: "return", issued_at: "2026-12-20T10:00:00Z" },
      order: { id: "o1", grand_total: "17840.00", discount_total: "0", customer_name: "منى" },
      lines: [{ variant_id: "v1", title: "قميص", sku: "SH-1", quantity: 2, unit_price: "450.00", total: "900.00", returned_qty: 2 }],
      tenders: [],
    });
    expect(r.total).toBe(900);
    expect(r.kind).toBe("return");
  });
});
