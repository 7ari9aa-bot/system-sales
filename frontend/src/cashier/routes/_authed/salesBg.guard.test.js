import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Sales log is white fill-screen (HAMED 2026-12-24), never the old warm beige palette.
const files = [
  "./sales.index.jsx",
  "../../components/sales/InvoiceRowActions.jsx",
  "../../components/sales/SalesLogFilters.jsx",
  "../../components/sales/SalesLogTable.jsx",
].map((f) => readFileSync(new URL(f, import.meta.url), "utf8"));

describe("sales log theme", () => {
  it("page background is white and fills the screen", () => {
    expect(files[0]).toContain("bg-white");
    expect(files[0]).not.toContain("PageHero");
  });
  it("sticky header lives on th cells with separate borders, so it never clips or overlaps rows", () => {
    const table = files[3];
    expect(table).toContain("sticky top-0 z-10");
    expect(table).toContain("border-separate border-spacing-0");
    expect(table).not.toContain('<thead className="sticky');
    expect(table).not.toContain("table-fixed border-collapse");
  });
  it("a short day fills with real aggregates of the displayed rows, not a void", () => {
    expect(files[0]).toContain("ملخص الفواتير المعروضة");
    expect(files[0]).toContain("الدفع في المعروض");
    expect(files[0]).toContain("الإيصال الإلكتروني");
  });
  it("no warm beige hex palette remains", () => {
    for (const src of files) {
      expect(src).not.toMatch(/FAF7F2|F6F0E6|efe6d8|efe7da|e3d6c2|FFFDFA|FFF7EE|FFF4E8/i);
    }
  });
});
