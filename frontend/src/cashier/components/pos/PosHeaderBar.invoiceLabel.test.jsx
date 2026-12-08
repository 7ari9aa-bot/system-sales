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

// Luna live finding 6 (speed round 2): the date and time rendered glued —
// «08/12/202606:29». Root cause: `{dayLabel} {timeLabel}` in one text node
// inside the RTL cashier root; the bare space between the Latin-digit date
// and time collapses visually (ReturnHeaderBar already documents and avoids
// this). Date and time must be separate elements with a visible separator.
describe("PosHeaderBar date/time", () => {
  it("renders date and time as separate elements with a separator, never glued", () => {
    const html = renderToStaticMarkup(<PosHeaderBar invoiceNo="جديدة" cashier="سارة" />);
    // No single text run of <date digits><space><time>.
    expect(html).not.toMatch(/\d{4}\s+\d{2}:\d{2}/);
    // Date element, separator, then the time element.
    // The ar-EG date carries RLM marks around the slashes (08‏/12‏/2026).
    expect(html).toMatch(/data-testid="pos-header-date"[^>]*>[^<]*\d{2}‏?\/‏?\d{2}‏?\/‏?\d{4}[^<]*<\/span>/);
    expect(html).toMatch(/data-testid="pos-header-datetime-separator"[^>]*>·<\/span>/);
    expect(html).toMatch(/data-testid="pos-header-time"[^>]*>[^<]*\d{2}:\d{2}[^<]*<\/span>/);
  });
});

describe("PosHeaderBar invoice line", () => {
  it("never renders 'فاتورة رقم جديدة'", () => {
    const html = renderToStaticMarkup(<PosHeaderBar invoiceNo="جديدة" cashier="سارة" />);
    expect(html).toContain("فاتورة جديدة");
    expect(html).not.toContain("فاتورة رقم جديدة");
  });
});
