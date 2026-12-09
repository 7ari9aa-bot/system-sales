// @vitest-environment jsdom
/**
 * Shop redesign, failing-first: the pure helpers the five pages share.
 *
 * The receipt preview's tax maths is the one place a wrong number reaches the
 * customer: 700 incl 14% must read 86.0 tax, not 98 and not 85.96. The bulk
 * hook must send exactly the changed keys, and the branch loader must flatten
 * workspaces into one list of branches.
 */
import { describe, expect, it, vi } from "vitest";

import {
  PAYMENT_METHODS,
  currencyLabel,
  effectivePaymentMethods,
  formatArabicDate,
  formatReceiptMoney,
  loadShopBranches,
  receiptTax,
} from "./redesignSettings";

describe("receiptTax", () => {
  it("700 incl 14% carries 86.0 tax", () => {
    const r = receiptTax({ total: 700, rate: 14, inclusive: true });
    expect(r.tax).toBe(86.0);
    expect(r.total).toBe(700);
    expect(r.inclusive).toBe(true);
  });

  it("700 incl 15% carries 91.3 tax", () => {
    expect(receiptTax({ total: 700, rate: 15, inclusive: true }).tax).toBe(91.3);
  });

  it("700 excl 14% adds 98.0 tax on top", () => {
    const r = receiptTax({ total: 700, rate: 14, inclusive: false });
    expect(r.tax).toBe(98.0);
    expect(r.total).toBe(798.0);
  });

  it("rate 0 means no tax at all", () => {
    const r = receiptTax({ total: 700, rate: 0, inclusive: true });
    expect(r.tax).toBe(0);
    expect(r.total).toBe(700);
  });

  it("a non-whole total rounds the tax to one decimal", () => {
    // 450 incl 14% -> 450 - 450/1.14 = 55.263... -> 55.3
    expect(receiptTax({ total: 450, rate: 14, inclusive: true }).tax).toBe(55.3);
  });
});

describe("formatReceiptMoney", () => {
  it("prints like the till receipt: two decimals, a space, then the sign", () => {
    expect(formatReceiptMoney(700, "EGP")).toBe("700.00 ج.م");
    expect(formatReceiptMoney(450, "EGP")).toBe("450.00 ج.م");
    expect(formatReceiptMoney(91.3, "SAR")).toBe("91.30 ر.س");
    expect(formatReceiptMoney(1234567.5, "EGP")).toBe("1,234,567.50 ج.م");
  });
});

describe("effectivePaymentMethods", () => {
  it("an unconfigured shop takes cash at the till, never nothing", () => {
    expect(effectivePaymentMethods([])).toEqual(["cash"]);
    expect(effectivePaymentMethods(undefined)).toEqual(["cash"]);
    expect(effectivePaymentMethods(["card"])).toEqual(["card"]);
  });
});

describe("formatArabicDate", () => {
  it("reads an ISO end date the Arabic way, unambiguous in any browser locale", () => {
    expect(formatArabicDate("2026-12-31")).toBe("31 ديسمبر 2026");
    expect(formatArabicDate("2027-01-05")).toBe("5 يناير 2027");
    expect(formatArabicDate("")).toBe("");
    expect(formatArabicDate("not-a-date")).toBe("");
  });
});

describe("currencyLabel", () => {
  it("labels EGP and SAR the way owners read them", () => {
    expect(currencyLabel("EGP")).toBe("ج.م");
    expect(currencyLabel("SAR")).toBe("ر.س");
    expect(currencyLabel("AED")).toBe("AED");
  });
});

describe("PAYMENT_METHODS", () => {
  it("covers the three till methods and nothing else", () => {
    expect(PAYMENT_METHODS.map((m) => m.value)).toEqual(["cash", "card", "wallet"]);
  });
});

describe("loadShopBranches", () => {
  it("flattens workspaces into branches carrying their workspace name", async () => {
    const api = vi.fn(async (path) => {
      if (path === "/hierarchy/workspaces") {
        return { items: [{ id: "w1", name: "المحل" }] };
      }
      if (path === "/hierarchy/workspaces/w1/locations") {
        return {
          items: [
            { id: "b1", name: "الفرع الرئيسي", code: "MAIN", is_active: true, hours: null },
            { id: "b2", name: "فرع المعادي", code: "MAADI", is_active: false, hours: { mon: { closed: true } } },
          ],
        };
      }
      throw new Error(`unexpected ${path}`);
    });
    const branches = await loadShopBranches(api);
    expect(branches).toEqual([
      { id: "b1", name: "الفرع الرئيسي", code: "MAIN", is_active: true, hours: null, workspaceId: "w1", workspaceName: "المحل" },
      { id: "b2", name: "فرع المعادي", code: "MAADI", is_active: false, hours: { mon: { closed: true } }, workspaceId: "w1", workspaceName: "المحل" },
    ]);
  });

  it("a workspace whose locations fail to load contributes nothing instead of failing the page", async () => {
    const api = vi.fn(async (path) => {
      if (path === "/hierarchy/workspaces") return { items: [{ id: "w1", name: "المحل" }] };
      throw new Error("down");
    });
    const rows = await loadShopBranches(api);
    expect([...rows]).toEqual([]);
    expect(rows.partialError?.message).toBe("down");
  });
});
