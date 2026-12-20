import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { arabicCount } from "@/cashier/lib/format";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const readBackend = (p) =>
  readFileSync(new URL(`../../../backend/${p}`, import.meta.url), "utf8");

describe("live11 search on every surface", () => {
  it("dashboard/inventory/till/receipt search index variant colour+size tokenized", () => {
    // Production option_values shape: {"color": "بيج", "size": "M"} — the
    // colour is not in the product title, so title-only search missed it.
    for (const p of [
      "app/core/search.py",
      "app/modules/pos/stock_view.py",
      "app/modules/pos/service.py",
      "app/modules/pos/receipt_reads.py",
      "app/modules/catalog/services/products.py",
    ]) {
      const src = readBackend(p);
      expect(src, p).toContain("option_values");
      // Tokenized: either an inline split or the shared meaningful_tokens
      // (global search caps/drops punctuation-only tokens there).
      expect(src, p).toMatch(/\.split\(\)|meaningful_tokens\(/);
    }
    const global = readBackend("app/core/search.py");
    expect(global).toContain("option_values->>'color'");
    expect(global).not.toContain("p.title ILIKE :q ESCAPE '\\\\') \"\n                    \"ORDER BY ts_rank");
  });

  it("counters agree in Arabic, with a space, including negatives", () => {
    const forms = { zero: "لا فواتير", one: "فاتورة واحدة", two: "فاتورتان", few: "فواتير", many: "فاتورة" };
    expect(arabicCount(0, forms)).toBe("لا فواتير");
    expect(arabicCount(1, forms)).toBe("فاتورة واحدة");
    expect(arabicCount(2, forms)).toBe("فاتورتان");
    expect(arabicCount(5, forms)).toBe("5 فواتير");
    expect(arabicCount(25, forms)).toBe("25 فاتورة");
    expect(arabicCount(-3, forms)).toBe("-3 فاتورة");
    for (const p of [
      "../cashier/components/products/ProductsCatalogPage.jsx",
      "../cashier/routes/_authed/sales.index.jsx",
      "../cashier/routes/_authed/sales.$invoiceId.jsx",
    ]) {
      expect(read(p), p).toContain("arabicCount(");
    }
  });

  it("pending refunds label the receipt number as the invoice, not the order number", () => {
    const panel = read("../cashier/components/returns/PendingRefundsPanel.jsx");
    expect(panel).toContain("row.receipt_number || row.order_number");
    const service = readBackend("app/modules/pos/service.py");
    expect(service).toContain('"receipt_number": row[6]');
  });
});
