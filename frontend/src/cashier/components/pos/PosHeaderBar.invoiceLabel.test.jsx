import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import PosHeaderBar, { invoiceLabel } from "./PosHeaderBar";

// The header used to read "فاتورة رقم جديدة": pos.jsx passes the word "جديدة"
// (or "بعد <last number>") as the invoice number, and the header prefixed it
// with "فاتورة رقم" regardless, so a fresh invoice read as if its number were
// the word "new".
describe("invoiceLabel", () => {
  it("a fresh invoice reads as new, not as number 'new'", () => {
    expect(invoiceLabel("جديدة")).toBe("فاتورة جديدة");
    expect(invoiceLabel("")).toBe("فاتورة جديدة");
    expect(invoiceLabel(null)).toBe("فاتورة جديدة");
  });

  it("a numbered invoice keeps its number", () => {
    expect(invoiceLabel("POS-1")).toBe("فاتورة رقم POS-1");
  });

  it("the next invoice after a receipt says so, without a fake number", () => {
    expect(invoiceLabel("بعد 123")).toBe("فاتورة جديدة بعد رقم 123");
    expect(invoiceLabel("بعد 123")).not.toContain("فاتورة رقم");
  });
});

describe("PosHeaderBar invoice line", () => {
  it("never renders 'فاتورة رقم جديدة'", () => {
    const html = renderToStaticMarkup(<PosHeaderBar invoiceNo="جديدة" cashier="سارة" />);
    expect(html).toContain("فاتورة جديدة");
    expect(html).not.toContain("فاتورة رقم جديدة");
  });
});
