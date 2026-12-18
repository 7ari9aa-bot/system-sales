import { beforeEach, describe, expect, it, vi } from "vitest";

const { pos } = vi.hoisted(() => ({ pos: { quote: vi.fn(), recordSale: vi.fn(), receipt: vi.fn() } }));
vi.mock("./posApi", async () => {
  const real = await vi.importActual("./posApi");
  return { posApi: pos, newIntent: real.newIntent };
});

import { createSaleSession } from "./saleSession";

const cart = [{ variantId: "v1", qty: 2 }];
beforeEach(() => {
  vi.clearAllMocks();
  pos.receipt.mockResolvedValue({ id: "r" });
});

describe("quote", () => {
  it("asks the backend for the total instead of computing it", async () => {
    pos.quote.mockResolvedValue({ subtotal: "50.00", discount_total: "7.50", grand_total: "42.50" });
    const q = await createSaleSession("sess-1").quote({ cart, discountTotal: "7.50" });
    expect(q.total).toBe("42.50");
    expect(pos.quote).toHaveBeenCalledWith("sess-1", { items: [{ variant_id: "v1", quantity: 2 }], discountTotal: "7.50" });
  });
  it("carries the coupon code and picked customer, and surfaces the offer discount", async () => {
    pos.quote.mockResolvedValue({
      subtotal: "100.00",
      discount_total: "10.00",
      grand_total: "90.00",
      offer_discount: "10.00",
      applied_offers: [{ rule_id: "r1", name: "خصم العيد", code: "EID10", amount: "10.00" }],
    });
    const q = await createSaleSession("sess-1").quote({ cart, couponCode: "EID10", customerId: "c1" });
    expect(q.total).toBe("90.00");
    expect(q.offerDiscount).toBe("10.00");
    expect(q.appliedOffers[0].code).toBe("EID10");
    expect(pos.quote).toHaveBeenCalledWith("sess-1", {
      items: [{ variant_id: "v1", quantity: 2 }],
      discountTotal: undefined,
      couponCode: "EID10",
      customerId: "c1",
    });
  });
  it("carries the typed phone/name so eligibility matches the sale, unless picked", async () => {
    pos.quote.mockResolvedValue({ subtotal: "100.00", discount_total: "10.00", grand_total: "90.00" });
    await createSaleSession("sess-1").quote({
      cart,
      couponCode: "MINE",
      customerPhone: "01012345678",
      customerName: "عميل جديد",
    });
    expect(pos.quote).toHaveBeenLastCalledWith("sess-1", {
      items: [{ variant_id: "v1", quantity: 2 }],
      discountTotal: undefined,
      couponCode: "MINE",
      customerId: undefined,
      customerPhone: "01012345678",
      customerName: "عميل جديد",
    });
    // A picked customer wins: the typed fields are not sent beside them,
    // exactly as in the sale payload.
    await createSaleSession("sess-1").quote({
      cart,
      customerId: "c1",
      customerPhone: "01012345678",
      customerName: "عميل جديد",
    });
    expect(pos.quote).toHaveBeenLastCalledWith(
      "sess-1",
      expect.objectContaining({ customerId: "c1", customerPhone: undefined, customerName: undefined }),
    );
  });
  it("an empty cart has a zero total without calling the backend", async () => {
    const q = await createSaleSession("sess-1").quote({ cart: [] });
    expect(q.total).toBe("0.00");
    expect(pos.quote).not.toHaveBeenCalled();
  });
});

describe("confirm: a sale is recorded, never paid", () => {
  const sale0 = { cart, customerId: "c1" };
  beforeEach(() => {
    pos.recordSale.mockReset();
    pos.recordSale.mockResolvedValue({ receipt_id: "r1" });
  });

  it("goes to the register's /sales route with items and customer, and NO payment field", async () => {
    const sale = createSaleSession("sess-1", "reg-1");
    const out = await sale.confirm({ ...sale0, discountTotal: "5.00" });
    const [registerId, payload] = pos.recordSale.mock.calls[0];
    expect(registerId).toBe("reg-1");
    expect(payload).toEqual({ items: [{ variant_id: "v1", quantity: 2 }], customerId: "c1", discountTotal: "5.00" });
    for (const k of ["tenders", "method", "amount", "tenderedCash"]) expect(payload).not.toHaveProperty(k);
    expect(out.detail).toEqual({ id: "r" });
  });

  it("sends the typed phone and name when no customer was picked", async () => {
    const sale = createSaleSession("sess-1", "reg-1");
    await sale.confirm({ cart, customerPhone: "01012345678", customerName: "أحمد" });
    const [, payload] = pos.recordSale.mock.calls[0];
    expect(payload.customerPhone).toBe("01012345678");
    expect(payload.customerName).toBe("أحمد");
    expect(payload.customerId).toBeUndefined();
  });

  it("an explicitly picked customer wins: the typed phone is NOT sent", async () => {
    const sale = createSaleSession("sess-1", "reg-1");
    await sale.confirm({ cart, customerId: "c1", customerPhone: "01012345678", customerName: "أحمد" });
    const [, payload] = pos.recordSale.mock.calls[0];
    expect(payload.customerId).toBe("c1");
    expect(payload.customerPhone).toBeUndefined();
    expect(payload.customerName).toBeUndefined();
  });

  it("a different phone is a different sale: a retry never replays the old phone under the same key", async () => {
    pos.recordSale.mockRejectedValue(Object.assign(new Error("network"), { status: 0 }));
    const sale = createSaleSession("sess-1", "reg-1");
    await expect(sale.confirm({ cart, customerPhone: "01011111111" })).rejects.toThrow();
    await expect(sale.confirm({ cart, customerPhone: "01022222222" })).rejects.toThrow();
    await expect(sale.confirm({ cart, customerPhone: "01022222222" })).rejects.toThrow();
    const keys = pos.recordSale.mock.calls.map((c) => c[2].key);
    expect(keys[0]).not.toBe(keys[1]); // changed phone -> new intent
    expect(keys[1]).toBe(keys[2]); // same phone retried -> same intent
  });

  it("sends the coupon code with the sale, and a changed code is a new intent", async () => {
    const sale = createSaleSession("sess-1", "reg-1");
    await sale.confirm({ ...sale0, couponCode: "EID10" });
    expect(pos.recordSale.mock.calls[0][1].couponCode).toBe("EID10");
    pos.recordSale.mockRejectedValue(Object.assign(new Error("network"), { status: 0 }));
    await expect(sale.confirm({ ...sale0, couponCode: "EID10" })).rejects.toThrow();
    await expect(sale.confirm({ ...sale0, couponCode: "EID10" })).rejects.toThrow();
    await expect(sale.confirm({ ...sale0, couponCode: "OTHER" })).rejects.toThrow();
    const keys = pos.recordSale.mock.calls.map((c) => c[2].key);
    expect(keys[1]).toBe(keys[2]); // same coupon retried -> same intent, one redemption
    expect(keys[2]).not.toBe(keys[3]); // changed coupon -> new intent
  });

  it("hands the server's phone notice back to the till", async () => {
    pos.recordSale.mockResolvedValue({ receipt_id: "r1", customer_notice: "phone_not_recorded" });
    const out = await createSaleSession("sess-1", "reg-1").confirm({ cart, customerPhone: "0101" });
    expect(out.customerNotice).toBe("phone_not_recorded");
  });

  it("no notice when the phone was attached", async () => {
    const out = await createSaleSession("sess-1", "reg-1").confirm({ cart, customerPhone: "01012345678" });
    expect(out.customerNotice).toBeNull();
  });

  it("a retry of the SAME cart re-sends the SAME key; a changed cart gets a new one", async () => {
    pos.recordSale.mockRejectedValueOnce(Object.assign(new Error("network"), { status: 0 })).mockResolvedValueOnce({ receipt_id: "r1" });
    const sale = createSaleSession("sess-1", "reg-1");
    await expect(sale.confirm(sale0)).rejects.toThrow();
    await sale.confirm(sale0);
    const keys = pos.recordSale.mock.calls.map((c) => c[2].key);
    expect(keys[0]).toBe(keys[1]);

    // The retry succeeded, so the key was released; a failed attempt on a DIFFERENT cart is a new intent.
    pos.recordSale.mockRejectedValueOnce(Object.assign(new Error("network"), { status: 0 }));
    await expect(sale.confirm({ ...sale0, cart: [{ variantId: "v1", qty: 3 }] })).rejects.toThrow();
    pos.recordSale.mockRejectedValueOnce(Object.assign(new Error("network"), { status: 0 }));
    await expect(sale.confirm({ ...sale0, cart: [{ variantId: "v1", qty: 4 }] })).rejects.toThrow();
    const calls = pos.recordSale.mock.calls;
    expect(calls).toHaveLength(4);
    expect(calls[3][2].key).not.toBe(calls[2][2].key);
  });

  it("the invoice note travels with the sale, and is left out when there is none", async () => {
    const sale = createSaleSession("sess-1", "reg-1");
    await sale.confirm({ ...sale0, note: "هدية" });
    await sale.confirm(sale0);
    expect(pos.recordSale.mock.calls[0][1].note).toBe("هدية");
    expect(pos.recordSale.mock.calls[1][1].note).toBeUndefined();
  });

  it("another note after a failure is a different invoice (new key); the same note replays the same key", async () => {
    const down = () => Object.assign(new Error("network"), { status: 0 });
    pos.recordSale.mockRejectedValueOnce(down()).mockRejectedValueOnce(down()).mockRejectedValueOnce(down());
    const sale = createSaleSession("sess-1", "reg-1");
    await expect(sale.confirm({ ...sale0, note: "a" })).rejects.toThrow();
    await expect(sale.confirm({ ...sale0, note: "a" })).rejects.toThrow();
    await expect(sale.confirm({ ...sale0, note: "b" })).rejects.toThrow();
    const keys = pos.recordSale.mock.calls.map((c) => c[2].key);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("a double tap sends ONE request, and an empty cart never reaches the backend", async () => {
    let release;
    pos.recordSale.mockImplementation(() => new Promise((r) => (release = () => r({ receipt_id: "r1" }))));
    const sale = createSaleSession("sess-1", "reg-1");
    const a = sale.confirm(sale0);
    const b = sale.confirm(sale0);
    release();
    await Promise.all([a, b]);
    expect(pos.recordSale).toHaveBeenCalledTimes(1);
    await expect(sale.confirm({ cart: [] })).rejects.toThrow(/empty/i);
  });

  it("a line's own discount makes it a different sale (new key)", async () => {
    pos.recordSale.mockRejectedValueOnce(Object.assign(new Error("network"), { status: 0 })).mockResolvedValueOnce({ receipt_id: "r1" });
    const sale = createSaleSession("sess-1", "reg-1");
    const withPct = (discountPct) => ({ ...sale0, cart: [{ variantId: "v1", qty: 2, discountPct }] });
    await expect(sale.confirm(withPct(10))).rejects.toThrow();
    await sale.confirm(withPct(50));
    const keys = pos.recordSale.mock.calls.map((c) => c[2].key);
    expect(keys[0]).not.toBe(keys[1]);
  });
});
