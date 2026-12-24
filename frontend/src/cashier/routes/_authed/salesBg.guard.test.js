import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Sales log must use the dashboard theme tokens, not the old warm beige palette.
const files = [
  "./sales.index.jsx",
  "../../components/sales/InvoiceRowActions.jsx",
  "../../components/sales/SalesLogFilters.jsx",
  "../../components/sales/SalesLogTable.jsx",
].map((f) => readFileSync(new URL(f, import.meta.url), "utf8"));

describe("sales log theme", () => {
  it("page background uses bg-background token", () => {
    expect(files[0]).toContain("bg-background");
  });
  it("no warm beige hex palette remains", () => {
    for (const src of files) {
      expect(src).not.toMatch(/FAF7F2|F6F0E6|efe6d8|efe7da|e3d6c2|FFFDFA|FFF7EE|FFF4E8/i);
    }
  });
});
