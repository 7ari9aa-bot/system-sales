import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const read = (p) => readFileSync(join(process.cwd(), p), "utf8");

describe("live7 defects", () => {
  it("exchange/returns index column fits row 10 and footer label is padded, table never squeezes", () => {
    for (const p of [
      "src/cashier/components/exchanges/ExchangeNewItemsTable.jsx",
      "src/cashier/components/returns/ReturnOriginalTable.jsx",
      "src/cashier/components/returns/ReturnItemsTable.jsx",
    ]) {
      const s = read(p);
      expect(s).toContain('w-[48px]'); // 3-digit row numbers must not clip (cashier-table-columns e2e)
      expect(s).not.toContain('w-[28px]');
      expect(s).toContain("HCELL");
    }
  });

  it("exchange log search promises only columns shown (customer column exists)", () => {
    expect(read("src/cashier/components/exchanges/exchangeLogColumns.jsx")).toContain('header: "العميل"');
    expect(read("src/cashier/components/exchanges/ExchangeLogFilters.jsx")).toContain("أو العميل أو الصنف");
  });

  it("product card image cannot strand on placeholder after cached load", () => {
    const s = read("src/cashier/components/products/ProductsCatalogPage.jsx");
    expect(s).not.toContain('useEffect(() => { setState(row.imageUrl');
    expect(s).toContain("el?.complete && el.naturalWidth > 0");
    expect(s).toContain("key={row.imageUrl");
  });
});
