import { describe, expect, it } from "vitest";
import { dayOf, filterRows, rowFromDetail, saleReceipts, totalsOf } from "./salesLog";
import { statusOf } from "./receiptAdapter";

const detail = (over = {}) => ({
  receipt: { id: "r1", number: "POS-20261020-AAA", kind: "sale", issued_at: "2026-10-20T09:20:07+00:00", tendered_amount: "400.00", change_amount: "100.00" },
  order: { id: "o1", number: "ORD-1", grand_total: "590.00", discount_total: "0.00", fully_returned: false },
  lines: [
    { variant_id: "v1", title: "قميص", sku: "SH-1", quantity: 2, unit_price: "120.00", total: "240.00", returned_qty: 0 },
    { variant_id: "v2", title: "جينز", sku: "JE-1", quantity: 1, unit_price: "350.00", total: "350.00", returned_qty: 0 },
  ],
  tenders: [{ method: "cash", amount: "300.00", status: "captured" }, { method: "card", amount: "290.00", status: "captured" }],
  ...over,
});

describe("saleReceipts", () => {
  it("keeps sales and drops refund/return receipts", () => {
    expect(saleReceipts([{ kind: "sale" }, { kind: "refund" }, { kind: "return" }, { kind: "sale" }])).toHaveLength(2);
  });
});

describe("rowFromDetail", () => {
  it("takes total, pieces and payment from the server's receipt", () => {
    const r = rowFromDetail(detail());
    expect(r).toMatchObject({ number: "POS-20261020-AAA", total: 590, pieces: 3, payment: "mixed", status: "paid" });
    expect(r.paymentLabel).toBe("نقدي + بطاقة");
  });
  it("a sale recorded with no payment has NO payment method (never an invented cash)", () => {
    expect(rowFromDetail(detail({ tenders: [] })).payment).toBeNull();
  });
  it("a single tender keeps its own method", () => {
    expect(rowFromDetail(detail({ tenders: [{ method: "card", amount: "590.00", status: "captured" }] })).payment).toBe("card");
  });
  it("carries the cashier only when it is known", () => {
    expect(rowFromDetail(detail(), { cashier: "منى" }).receipt.cashier).toBe("منى");
    expect(rowFromDetail(detail()).receipt.cashier).toBe("");
  });
  it("names the customer from the server record, never invented (finding 6)", () => {
    expect(rowFromDetail(detail()).customerName).toBe("عميل نقدي");
    const named = detail();
    named.order = { ...named.order, customer_name: "عميل اختبار UX" };
    expect(rowFromDetail(named).customerName).toBe("عميل اختبار UX");
  });
});

describe("status comes from what was really returned", () => {
  const items = (q1, q2) => [{ returnedQty: q1 }, { returnedQty: q2 }];
  it("nothing returned -> paid", () => expect(statusOf({ fully_returned: false }, items(0, 0))).toBe("paid"));
  it("some units returned -> partial_return", () => expect(statusOf({ fully_returned: false }, items(1, 0))).toBe("partial_return"));
  it("the server says fully returned -> returned", () => expect(statusOf({ fully_returned: true }, items(2, 1))).toBe("returned"));
});

describe("filterRows / totalsOf", () => {
  const rows = [
    rowFromDetail(detail()),
    rowFromDetail(detail({ receipt: { id: "r2", number: "POS-20261019-BBB", kind: "sale", issued_at: "2026-10-19T10:00:00+00:00", tendered_amount: "590.00", change_amount: "0.00" }, tenders: [{ method: "card", amount: "590.00", status: "captured" }] })),
  ];
  it("filters by day range inclusive", () => expect(filterRows(rows, { from: "2026-10-20", to: "2026-10-20" })).toHaveLength(1));
  it("each end of the range cuts on its own", () => {
    expect(filterRows(rows, { from: "2026-10-20" }).map((r) => dayOf(r.date))).toEqual(["2026-10-20"]);
    expect(filterRows(rows, { to: "2026-10-19" }).map((r) => dayOf(r.date))).toEqual(["2026-10-19"]);
    expect(filterRows(rows, { from: "2026-10-21" })).toHaveLength(0);
  });
  it("filters by payment method when rows carry payments", () => expect(filterRows(rows, { payment: "card" })).toHaveLength(2));
  it("searches by number or by item code/name", () => {
    expect(filterRows(rows, { term: "bbb" })).toHaveLength(1);
    expect(filterRows(rows, { term: "je-1" })).toHaveLength(2);
    expect(filterRows(rows, { term: "جينز" })).toHaveLength(2);
    expect(filterRows(rows, { term: "zzz" })).toHaveLength(0);
  });
  it("totals add exactly", () => expect(totalsOf(rows)).toEqual({ total: 1180, returned: 0, net: 1180, pieces: 6, piecesNet: 6, voided: 0, voidedCount: 0, exchangeTotal: 0, exchangeCount: 0, remaining: 0, remainingCount: 0, returnedCount: 0, count: 2 }));
  it("empty list totals zero", () => expect(totalsOf([])).toEqual({ total: 0, returned: 0, net: 0, pieces: 0, piecesNet: 0, voided: 0, voidedCount: 0, exchangeTotal: 0, exchangeCount: 0, remaining: 0, remainingCount: 0, returnedCount: 0, count: 0 }));
});

describe("Cairo day cut + full search + status filters (defects 1,3,4)", () => {
  it("01:30 Cairo winter is the next Cairo day, not the UTC day", () => {
    // 2026-12-24T23:30Z = 2026-12-25 01:30 in Cairo (UTC+2 winter)
    expect(dayOf("2026-12-24T23:30:00Z")).toBe("2026-12-25");
    // summer DST (UTC+3): 21:30Z = 00:30 next day Cairo
    expect(dayOf("2026-07-01T21:30:00Z")).toBe("2026-07-02");
  });
  const rich = [
    { number: "POS-1", date: "2026-12-24T23:30:00Z", customerName: "محمود سامي", customerPhone: "01223456789",
      cashier: "أحمد سمير", paymentLabel: "بطاقة ••4821", payments: [{ method: "card", referenceLast4: "4821" }],
      status: "partial", remaining: 500, isExchange: false, items: [], sessionId: "s1", total: 1000, returnedTotal: 0, netTotal: 1000, pieces: 1 },
    { number: "POS-2", date: "2026-12-24T10:00:00Z", customerName: "عميل نقدي", customerPhone: "",
      cashier: "منى خالد", paymentLabel: "نقدي", payments: [{ method: "cash" }],
      status: "cancelled", remaining: 0, isExchange: true, items: [], sessionId: "s2", total: 300, returnedTotal: 0, netTotal: 300, pieces: 1 },
  ];
  it("searches customer, phone, cashier and card last4", () => {
    expect(filterRows(rich, { term: "محمود" })).toHaveLength(1);
    expect(filterRows(rich, { term: "0122345" })).toHaveLength(1);
    expect(filterRows(rich, { term: "منى" })).toHaveLength(1);
    expect(filterRows(rich, { term: "4821" })).toHaveLength(1);
  });
  it("isolates cancelled, remaining and exchange", () => {
    expect(filterRows(rich, { status: "cancelled" }).map((r) => r.number)).toEqual(["POS-2"]);
    expect(filterRows(rich, { status: "partial" }).map((r) => r.number)).toEqual(["POS-1"]);
    expect(filterRows(rich, { status: "exchange" }).map((r) => r.number)).toEqual(["POS-2"]);
    expect(filterRows(rich, { payment: "account" })).toHaveLength(1);
    expect(filterRows(rich, { sessionId: "s2" })).toHaveLength(1);
  });
  it("date filter uses the Cairo day", () => {
    expect(filterRows(rich, { from: "2026-12-25", to: "2026-12-25" }).map((r) => r.number)).toEqual(["POS-1"]);
  });
  it("totals keep cancelled out and sum remaining", () => {
    const t = totalsOf(rich);
    expect(t.net).toBe(1000);
    expect(t.voided).toBe(300);
    expect(t.remaining).toBe(500);
  });
});
