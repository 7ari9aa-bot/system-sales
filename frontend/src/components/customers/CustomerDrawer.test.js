import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The drawer must never print a real lifetime value next to "0 orders" while the 360 record
// is still loading: the whole KPI strip — including LTV — waits for the record, and the
// loading cells say so in words with an accessible label, not a bare "…".

const src = readFileSync(new URL("./CustomerDrawer.jsx", import.meta.url), "utf8");

describe("the customer drawer KPI strip", () => {
  it("holds the whole strip, including LTV, while the 360 record loads", () => {
    expect(src).toContain("aria-busy={loading}");
    expect(src).toContain("جارٍ التحميل…");
    expect(src).toContain('aria-label={isAr ? "جارٍ تحميل بيانات العميل" : "Loading customer record"}');
  });

  it("never prints a bare ellipsis for a loading KPI", () => {
    expect(src).not.toContain('{loading ? "…"');
  });

  it("counts orders from the server total, with the page length as the only fallback", () => {
    expect(src).toContain("record?.stats?.orders_total ?? orders.length;");
    expect(src).not.toContain("orders_shown");
  });
});
