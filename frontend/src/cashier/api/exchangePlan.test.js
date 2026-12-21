import { describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { newIntent, posApi } from "./posApi";
import { fingerprint } from "./intentStore";
import { setQty, returnableLines } from "./returnPlan";
import { differenceMinor, exchangeErrorMessage, exchangeRequest, sendExchange, settlementKind, settlementPrompt, settlementSummary } from "./exchangePlan";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: vi.fn(async () => ({ ok: true })) }));

const sale = {
  order: { id: "o1", discount_total: "20.00" },
  lines: [{ variant_id: "v1", title: "قميص", sku: "SH", quantity: 3, unit_price: "120.00", returned_qty: 0 }],
};
const back = (q) => setQty(returnableLines(sale), "v1", q);
const repl = [{ variantId: "n1", qty: 2 }];

describe("difference", () => {
  it("replacement 300 vs 1 unit back (113.33) -> customer pays 186.67", () => expect(differenceMinor(sale, back(1), "300.00")).toBe(18667));
  it("replacement cheaper than the return -> negative (refund)", () => expect(differenceMinor(sale, back(3), "100.00")).toBe(10000 - 34000));
  it("equal -> 0", () => expect(differenceMinor(sale, back(1), "113.33")).toBe(0));
  it("missing quote counts as 0, never NaN", () => expect(differenceMinor(sale, back(1), undefined)).toBe(-11333));
});

describe("settlementKind", () => {
  it("pay / refund / even", () => expect([settlementKind(5), settlementKind(-5), settlementKind(0)]).toEqual(["pay", "refund", "even"]));
});

describe("exchangeRequest", () => {
  it("needs something to return and something to replace it with", () => {
    expect(() => exchangeRequest(sale, back(0), repl)).toThrow();
    expect(() => exchangeRequest(sale, back(1), [])).toThrow();
  });
  it("is accepted by the real posApi.exchange and posted as the backend expects", async () => {
    const req = exchangeRequest(sale, back(1), repl, { restock: false });
    await posApi.exchange("sess-1", req, newIntent());
    const [path, opts] = api.mock.calls.at(-1);
    expect(path).toBe("/pos/sessions/sess-1/exchanges");
    expect(opts.body).toEqual({
      order_id: "o1",
      return_lines: [{ variant_id: "v1", quantity: 1, condition: "sellable" }],
      new_lines: [{ variant_id: "n1", quantity: 2 }],
      restock: false,
    });
    expect(opts.headers["Idempotency-Key"]).toMatch(/^pos-/);
  });
  it("never carries a payment field, whatever the difference is", async () => {
    for (const q of [1, 3]) {
      await posApi.exchange("s", exchangeRequest(sale, back(q), repl), newIntent());
      const body = api.mock.calls.at(-1)[1].body;
      for (const k of ["tenders", "tendered_cash", "method", "amount"]) expect(k in body).toBe(false);
    }
  });
});

describe("exchangeErrorMessage", () => {
  it("maps the known refusals", () => {
    expect(exchangeErrorMessage(new Error("insufficient stock for variant"))).toMatch(/المخزون/);
    expect(exchangeErrorMessage(new Error("this session is closed; exchanges ride the open drawer"))).toMatch(/مغلقة/);
  });
  it("never hides an unknown error", () => expect(exchangeErrorMessage(new Error("boom 7"))).toBe("boom 7"));
});

describe("sendExchange", () => {
  it("waits and re-sends the SAME call while the first is in progress, then returns the replayed answer", async () => {
    const send = vi.fn().mockRejectedValueOnce(new Error("request with this Idempotency-Key is in progress")).mockResolvedValueOnce({ new_receipt_number: "POS-9" });
    expect(await sendExchange(send, { sleep: async () => {} })).toEqual({ new_receipt_number: "POS-9" });
    expect(send).toHaveBeenCalledTimes(2);
  });
  it("does not retry a real refusal (not enough stock)", async () => {
    const send = vi.fn().mockRejectedValue(new Error("insufficient stock for the replacement"));
    await expect(sendExchange(send, { sleep: async () => {} })).rejects.toThrow(/insufficient/);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("leaves restock out until chosen and carries the reason on the returned lines", () => {
    const req = exchangeRequest(sale, back(1), repl, { reason: "defect" });
    expect("restock" in req).toBe(false);
    expect(req.returnLines.every((l) => l.reason === "defect")).toBe(true);
    expect(exchangeRequest(sale, back(1), repl, { restock: false }).restock).toBe(false);
  });

  it("carries each returned piece's own shelf decision, and none for a piece without one", () => {
    const lines = [
      { ...back(1)[0], restock: true },
      { ...back(1)[0], variantId: "v2", restock: false },
      { ...back(1)[0], variantId: "v3" },
    ];
    const req = exchangeRequest(sale, lines, repl, {});
    expect(req.returnLines[0].restock).toBe(true);
    expect(req.returnLines[1].restock).toBe(false);
    expect("restock" in req.returnLines[2]).toBe(false);
  });
});

describe("the difference is real money", () => {
  const till = { take_payments: true, methods: ["cash", "card"], reference_required: ["card"], allow_on_account: false };

  it("sends the tender that covers a dearer replacement", () => {
    const req = exchangeRequest(sale, back(1), repl, {
      rules: till,
      differenceMinor: 18667,
      tenderLines: [{ method: "cash", amount: "186.67", tendered: "200" }],
    });
    expect(req.payments).toEqual([{ method: "cash", amount: "186.67", tendered: "200.00" }]);
  });

  it("refuses to complete while the difference is not covered", () => {
    expect(() =>
      exchangeRequest(sale, back(1), repl, { rules: till, differenceMinor: 18667, tenderLines: [] }),
    ).toThrow(/طريقة دفع/);
    expect(() =>
      exchangeRequest(sale, back(1), repl, {
        rules: till,
        differenceMinor: 18667,
        tenderLines: [{ method: "cash", amount: "100.00" }],
      }),
    ).toThrow(/أقل/);
  });

  it("sends the refund method for a cheaper replacement, and nothing when it is the original tenders", () => {
    expect(exchangeRequest(sale, back(3), repl, { rules: till, differenceMinor: -1000, refundMethod: "cash" }).refundMethod).toBe("cash");
    expect(exchangeRequest(sale, back(3), repl, { rules: till, differenceMinor: -1000 }).refundMethod).toBeUndefined();
  });

  it("moves no money on a till that takes no payments", () => {
    const req = exchangeRequest(sale, back(1), repl, {
      rules: { take_payments: false, methods: [] },
      differenceMinor: 18667,
      tenderLines: [{ method: "cash", amount: "186.67" }],
    });
    expect(req.payments).toBeUndefined();
    expect(req.refundMethod).toBeUndefined();
  });

  it("sends an equal swap with no settlement at all", () => {
    const req = exchangeRequest(sale, back(1), repl, { rules: till, differenceMinor: 0 });
    expect(req.payments).toBeUndefined();
  });
});

describe("what the screen says about the settlement", () => {
  it("prompts for the collection, the refund, or says nothing moves", () => {
    expect(settlementPrompt("pay", 5000, { takePayments: true })).toContain("تحصّل");
    expect(settlementPrompt("refund", -5000, { takePayments: true })).toContain("ترجع للعميل");
    expect(settlementPrompt("even", 0, { takePayments: true })).toContain("من غير تحصيل");
    expect(settlementPrompt("pay", 5000, { takePayments: false })).toContain("يُسجَّل");
  });

  it("reports what the SERVER settled, including the part never collected", () => {
    expect(settlementSummary({ settlement: "collected", settled_amount: "100.00", settled_by_method: { cash: "100.00" } })).toContain("اتحصّل فرق \u2066100.00\u00A0\u202Dج.م\u202C\u2069");
    const refunded = settlementSummary({ settlement: "refunded", settled_amount: "50.00", settled_by_method: { card: "50.00" }, uncollected: "0.00" });
    expect(refunded).toContain("اترد فرق \u206650.00\u00A0\u202Dج.م\u202C\u2069");
    expect(refunded).toContain("بطاقة 50.00");
    expect(settlementSummary({ settlement: "exchange_only" })).toContain("بدون فرق");
  });

  it("names the difference a no-payment till leaves on the invoice", () => {
    // A till that records no payments still moves goods and invoice value: the gap is on the
    // invoice, so the confirmation has to say how much, not just that nothing was collected.
    const text = settlementSummary({ settlement: "record_only", uncollected: "50.00" });
    expect(text).toContain("50.00");
    expect(text).toContain("الفاتورة");
    expect(settlementSummary({ settlement: "record_only" })).toContain("أمين الصندوق لا يسجّل مدفوعات");
    expect(
      settlementSummary({ settlement: "refunded", settled_amount: "20.00", uncollected: "30.00" }),
    ).toContain("لم تُحصَّل أصلًا");
  });
});

describe("the idempotency key follows the whole body", () => {
  // The screen used to fingerprint a hand-picked list, so correcting the condition, a tender line or
  // the refund method after a refusal kept the old key and the server answered 409 for reusing it
  // with a different body.
  const rules = {
    take_payments: true,
    methods: ["cash", "card"],
    reference_required: [],
    split_allowed: true,
  };
  const withCondition = (condition) => {
    const lines = setQty(returnableLines(sale), "v1", 1).map((l) => ({ ...l, condition }));
    return lines;
  };
  const print = (req) => fingerprint(req);

  it("a changed piece condition is a different request", () => {
    const base = exchangeRequest(sale, withCondition("sellable"), repl, { restock: true, rules });
    const damaged = exchangeRequest(sale, withCondition("damaged"), repl, { restock: true, rules });
    expect(print(base)).not.toBe(print(damaged));
  });

  it("a changed tender line or refund method is a different request", () => {
    const cash = exchangeRequest(sale, back(1), repl, {
      rules,
      differenceMinor: 1000,
      tenderLines: [{ method: "cash", amount: "10.00" }],
    });
    const card = exchangeRequest(sale, back(1), repl, {
      rules,
      differenceMinor: 1000,
      tenderLines: [{ method: "card", amount: "10.00" }],
    });
    expect(print(cash)).not.toBe(print(card));

    const auto = exchangeRequest(sale, back(1), repl, { rules, differenceMinor: -1000 });
    const chosen = exchangeRequest(sale, back(1), repl, {
      rules,
      differenceMinor: -1000,
      refundMethod: "card",
    });
    expect(print(auto)).not.toBe(print(chosen));
  });

  it("an identical resend keeps the key, so a lost response replays instead of repeating", () => {
    const a = exchangeRequest(sale, back(1), repl, { restock: true, rules, differenceMinor: 1000, tenderLines: [{ method: "cash", amount: "10.00" }] });
    const b = exchangeRequest(sale, back(1), repl, { restock: true, rules, differenceMinor: 1000, tenderLines: [{ method: "cash", amount: "10.00" }] });
    expect(print(a)).toBe(print(b));
  });
});

describe("the exchange message about money not yet returned", () => {
  const base = { settlement: "refunded", settled_amount: "100.00", settled_by_method: {}, uncollected: "0.00" };

  it("does not call a pending card reversal refunded", () => {
    const text = settlementSummary({
      ...base,
      refunded: "0.00",
      awaiting_confirmation: [{ refund_id: "r1", method: "card", amount: "100.00" }],
    });
    expect(text).toContain("اترد فرق \u20660.00\u00A0\u202Dج.م\u202C\u2069");
    expect(text).toContain("لا تزال تنتظر تأكيد الماكينة");
  });

  it("names the manual reversal a cash-only shop has to do", () => {
    const text = settlementSummary({
      ...base,
      terminal_only: [{ method: "card", amount: "30.00" }],
    });
    expect(text).toContain("يدويًا");
    expect(text).toContain("30.00");
  });
});

describe("the exchange methods the server actually knows", () => {
  it("sends bank_transfer, not transfer", () => {
    const text = settlementSummary({
      settlement: "refunded",
      settled_amount: "20.00",
      refunded: "20.00",
      settled_by_method: { bank_transfer: "20.00" },
    });
    expect(text).toContain("تحويل بنكي");
  });
});

describe("credit/gift exchange figures (PR #434 round three)", () => {
  it("labels credit_gift and manual in Arabic, never raw keys", () => {
    const text = settlementSummary({
      settlement: "refunded",
      settled_amount: "100.00",
      refunded: "100.00",
      settled_by_method: { credit_gift: "40.00", manual: "60.00" },
      uncollected: "0.00",
    });
    expect(text).toContain("رصيد المتجر/بطاقة هدية 40.00");
    expect(text).toContain("حساب العميل 60.00");
    expect(text).not.toContain("credit_gift");
    expect(text).not.toContain("manual");
  });
});
