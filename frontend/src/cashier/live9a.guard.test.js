import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fmtDateTime } from "./lib/format";
import { settlementPrompt } from "./api/exchangePlan";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live9-a exchange defects", () => {
  it("invoice search matches item name/colour locally and on the server", () => {
    const page = read("./routes/_authed/exchanges.index.jsx");
    expect(page).toContain("l.color");
    expect(page).toContain("l.title");
    const backend = readFileSync(new URL("../../../backend/app/modules/pos/receipt_reads.py", import.meta.url), "utf8");
    expect(backend).toContain("OrderItem.title");
    expect(backend).toContain("option_values");
    expect(backend).toContain("Customer.phone");
  });
  it("failed/edited search clears the old invoice, no load toast over view-only", () => {
    const page = read("./routes/_authed/exchanges.index.jsx");
    expect(page).toContain('setInvoice(null); setLines([]); setError("لا توجد فاتورة مطابقة');
    expect(page).not.toContain("تم تحميل الفاتورة ${inv.number}");
  });
  it("tables stack below 1800px and code/money columns are wide", () => {
    expect(read("./routes/_authed/exchanges.index.jsx")).toContain("min-[1800px]:grid-cols-2");
    for (const p of ["./components/returns/ReturnOriginalTable.jsx", "./components/exchanges/ExchangeNewItemsTable.jsx"]) {
      const src = read(p);
      expect(src).toContain('w-[84px]');
      expect(src).toContain('w-[92px]');
    }
  });
  it("لا فرق is said once", () => {
    expect(settlementPrompt("even", 0)).not.toContain("لا فرق");
    expect(read("./components/exchanges/ExchangeActionsBar.jsx")).not.toContain('"لا فرق"');
    expect(read("./components/exchanges/ExchangeSettlementBar.jsx")).toContain("لا فرق في القيمة");
  });
  it("invoice times are Cairo, naive server time is UTC", () => {
    // 18:00 UTC = 20:00 Cairo in December (UTC+2).
    expect(fmtDateTime("2026-12-10T18:00:00Z")).toContain("20:00");
    expect(fmtDateTime("2026-12-10T18:00:00")).toContain("20:00");
  });
});
