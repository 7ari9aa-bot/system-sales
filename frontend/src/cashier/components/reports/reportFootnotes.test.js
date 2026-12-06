import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The gross/net and Z footnotes are the contract with the reader: they say what each number
// is and what must never be added twice. Pin the wording, not just the arithmetic.

const salesSrc = readFileSync(new URL("./SalesReportSection.jsx", import.meta.url), "utf8");
const zSrc = readFileSync(new URL("./ZReportSection.jsx", import.meta.url), "utf8");

describe("the daily sales footnote", () => {
  it("says what was paid at the till before returns, not 'what customers actually paid'", () => {
    expect(salesSrc).toContain("ما دُفع عند الكاشير قبل المرتجعات");
    expect(salesSrc).not.toContain("ما دفعه العملاء فعلاً");
  });

  it("scopes the reconciliation to the same period, closed shifts, before shipping/tax", () => {
    expect(salesSrc).toContain("لنفس الفترة والورديات المغلقة");
    expect(salesSrc).toContain("قبل الشحن والضريبة إن وُجدا");
  });
});

describe("the Z footnote", () => {
  it("says the exchange difference is already inside the invoice and returns sums", () => {
    expect(zSrc).toContain("فرق الاستبدال محسوب داخل إجمالي الفواتير والمرتجعات");
    expect(zSrc).toContain("لا تُضِفه مرة أخرى");
  });
});
