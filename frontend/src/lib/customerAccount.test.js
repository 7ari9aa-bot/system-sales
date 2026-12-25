import { describe, expect, test } from "vitest";
import {
  balanceWords,
  centsToMoney,
  mayManageAccount,
  mayTakeMoney,
  parseAmountInput,
  postingEffectCents,
  toCents,
  validatePosting,
} from "./customerAccount";

describe("money is exact cents, never floats", () => {
  test("Decimal strings parse to cents and back", () => {
    expect(toCents("250.00")).toBe(25000);
    expect(toCents("-50.5")).toBe(-5050);
    expect(toCents("0")).toBe(0);
    expect(toCents("10.005")).toBeNull();
    expect(toCents("abc")).toBeNull();
    expect(toCents(null)).toBeNull();
    expect(centsToMoney(25000)).toBe("250.00");
    expect(centsToMoney(-5050)).toBe("-50.50");
    expect(centsToMoney(5)).toBe("0.05");
  });

  test("typed amounts accept Arabic-Indic digits, refuse fractions of a piaster", () => {
    expect(parseAmountInput("٥٠٠")).toEqual({ cents: 50000 });
    expect(parseAmountInput("٥٠٠٫٥٠")).toEqual({ cents: 50050 });
    expect(parseAmountInput(" 1,250.25 ")).toEqual({ cents: 125025 });
    expect(parseAmountInput("")).toEqual({ error: "empty" });
    expect(parseAmountInput("10.005")).toEqual({ error: "invalid" });
    expect(parseAmountInput("-5")).toEqual({ cents: -500 });
  });
});

describe("the balance in the shopkeeper's words", () => {
  test("positive is دين عليه, negative is عربون له, zero is settled", () => {
    expect(balanceWords(25000)).toEqual({ kind: "owes", cents: 25000 });
    expect(balanceWords(-20000)).toEqual({ kind: "credit", cents: 20000 });
    expect(balanceWords(0)).toEqual({ kind: "settled", cents: 0 });
  });

  test("payment and deposit lower the debt; an adjustment carries its direction", () => {
    expect(postingEffectCents("payment", 10000)).toBe(-10000);
    expect(postingEffectCents("deposit", 10000)).toBe(-10000);
    expect(postingEffectCents("adjustment", 10000, "raise")).toBe(10000);
    expect(postingEffectCents("adjustment", 10000, "lower")).toBe(-10000);
  });
});

describe("posting validation mirrors the server", () => {
  test("a payment cannot exceed the debt, and needs a debt at all", () => {
    expect(validatePosting({ kind: "payment", amountCents: 30000, balanceCents: 25000 }))
      .toBe("paymentExceedsDebt");
    expect(validatePosting({ kind: "payment", amountCents: 100, balanceCents: 0 }))
      .toBe("paymentNoDebt");
    expect(validatePosting({ kind: "payment", amountCents: 25000, balanceCents: 25000 }))
      .toBeNull();
  });

  test("amounts must be positive and an adjustment needs its reason", () => {
    expect(validatePosting({ kind: "deposit", amountCents: 0, balanceCents: 0 }))
      .toBe("amountPositive");
    expect(validatePosting({ kind: "deposit", amountCents: null, balanceCents: 0 }))
      .toBe("amountRequired");
    expect(validatePosting({ kind: "adjustment", amountCents: 100, balanceCents: 0, reason: " " }))
      .toBe("reasonRequired");
    expect(validatePosting({ kind: "adjustment", amountCents: 100, balanceCents: 0, reason: "دين قديم" }))
      .toBeNull();
  });
});

describe("permissions mirror the backend names", () => {
  const access = (codes) => ({ permissions: new Set(codes) });

  test("frontline money is customers:write; terms and adjustments are pos:override", () => {
    expect(mayTakeMoney(access(["customers:write"]))).toBe(true);
    expect(mayTakeMoney(access(["customers:read"]))).toBe(false);
    expect(mayManageAccount(access(["pos:override"]))).toBe(true);
    expect(mayManageAccount(access(["customers:write"]))).toBe(false);
  });

  test("unknown or still-loading access fails closed — no money or reminder controls", () => {
    // QA major (reminder fail-open): when the permission read fails or has
    // not landed yet, the panel must not offer taking money, managing terms
    // or sending a reminder and rely on the server's 403 to catch it.
    expect(mayTakeMoney(null)).toBe(false);
    expect(mayTakeMoney({ unknown: true })).toBe(false);
    expect(mayManageAccount(null)).toBe(false);
    expect(mayManageAccount({ unknown: true })).toBe(false);
  });
});
