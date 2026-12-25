import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The drawer must never print a real lifetime value next to "0 orders" while the 360 record
// is still loading: the whole KPI strip — including LTV — waits for the record, and the
// loading cells say so in words with an accessible label, not a bare "…".

const src =
  readFileSync(new URL("./CustomerDrawer.jsx", import.meta.url), "utf8") +
  // Status/channel labels were extracted to customerDrawerFormat.js
  // (maintainer MNT-01); the guard follows the code.
  readFileSync(new URL("./customerDrawerFormat.js", import.meta.url), "utf8");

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

describe("the customer drawer money summary (B12)", () => {
  it("shows gross purchases, returns and net — labelled — not the net alone", () => {
    // A 450 sale fully returned showed "Total Spent EGP 0" with no mention of the
    // purchase or the return: the net hid the sale. The strip must name all three.
    expect(src).toContain("إجمالي المشتريات");
    expect(src).toContain("المرتجعات");
    expect(src).toContain("صافي الإنفاق");
    expect(src).toContain("payments?.orders_total");
    expect(src).toContain("payments?.refunded_total");
    expect(src).not.toContain("إجمالي الإنفاق");
  });

  it("averages the order value over gross purchases, not the net", () => {
    // A 450 sale fully returned still had a 450 average order — dividing the
    // net (0) by the order count showed "average order EGP 0" and hid the sale.
    expect(src).toContain("gross / ordersCount");
    expect(src).not.toContain("ltv / ordersCount");
  });

  it("labels the orders-tab total as a gross/returns/net breakdown, not a bare total", () => {
    expect(src).toContain("الصافي");
    expect(src).toContain("formatCurrency(gross)");
    expect(src).toContain("formatCurrency(-refunded)");
    // The old header printed the net as "الإجمالي: EGP 0" next to a 450 order.
    expect(src).not.toContain("{isAr ? \"الإجمالي:\" : \"Total:\"}");
  });

  it("lists the customer's returns in the orders history, with their receipt number", () => {
    expect(src).toContain("record?.returns");
    expect(src).toContain("POS-RET");
    expect(src).toContain("المرتجعات");
  });

  it("translates order statuses instead of printing the raw English word", () => {
    // The record showed status "confirmed" in English with no translation.
    expect(src).toContain("مؤكّد");
    expect(src).toContain("confirmed");
    expect(src).not.toContain("{order.status}");
  });
});
