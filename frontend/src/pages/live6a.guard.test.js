import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { filterExchanges } from "@/cashier/api/exchangesLog";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live6-a products/exchange defects", () => {
  it("product cards: uniform crop, loading placeholder, honest no-image text", () => {
    const src = read("../cashier/components/products/ProductsCatalogPage.jsx");
    expect(src).toContain("aspect-[4/3]");
    expect(src).toContain("object-cover object-center");
    expect(src).not.toContain("object-contain");
    expect(src).toContain("animate-pulse");
    expect(src).toContain("onError");
    expect(src).toContain("لا توجد صورة");
    expect(src).not.toContain("مكان مخصص لصورة الموديل");
    // filters wrap instead of squeezing/clipping
    expect(src).toContain("min-w-[150px] flex-1 basis-[160px]");
    expect(src).toContain("flex-[2_1_260px]");
    // archive icon+label never squeezed
    expect(src).toContain("shrink-0 whitespace-nowrap"); // archive/restore DsButton, phase 3
  });

  it("exchange tables: headers/totals/search not clipped, view-only disables controls", () => {
    const orig = read("../cashier/components/returns/ReturnOriginalTable.jsx");
    const repl = read("../cashier/components/exchanges/ExchangeNewItemsTable.jsx");
    for (const src of [orig, repl]) {
      expect(src).not.toContain("min-w-[");
      expect(src).not.toContain("truncate whitespace-nowrap border border-slate-700");
      // Container widths: narrow below an 860px container, wide from 860px up.
      expect(src).toContain('<col className="w-[48px] @min-[860px]:w-[52px]" />'); // المقاس (48 narrow: header/value not clipped under 860px)
      expect(src).toContain('<col className="w-[52px] @min-[860px]:w-[84px]" />'); // اللون
      expect(src).toContain("whitespace-nowrap text-center"); // totals
    }
    expect(orig).toContain('<col className="w-[68px] @min-[860px]:w-[120px]" />'); // كود الصنف (live10: 84 wrapped the SKU and the fixed row clipped it; 68 narrow, 120 wide)
    expect(repl).toContain("colSpan={isEntryRow ? 3 : 1}");
    expect(repl).toContain('placeholder="الاسم أو اللون أو الباركود"');
    expect(repl).toContain("disabled={readOnly}");
    const page = read("../cashier/routes/_authed/exchanges.index.jsx");
    expect(page).toContain("readOnly={!session}");
    expect(page).toContain("وضع العرض فقط");
  });

  it("exchange log: search matches customer, columns keep width, no 0عملية", () => {
    const rows = [{ number: "EX-1", returnReceiptNumber: "R-1", invoiceNumber: "POS-1", newItem: "قميص", returnedItem: "بنطلون", customerName: "أحمد", date: "2026-12-10", returnedValue: 100, newValue: 120 }];
    expect(filterExchanges(rows, { term: "أحمد" })).toHaveLength(1);
    const log = read("../cashier/routes/_authed/exchanges.log.jsx");
    expect(log).toContain('tableClassName="min-w-[1120px]"');
    expect(log).toContain("arabicCount(rows.length");
    expect(log).not.toContain("عملية • تم تحصيل");
    const filters = read("../cashier/components/exchanges/ExchangeLogFilters.jsx");
    expect(filters).toContain("sm:col-span-2");
  });
});
