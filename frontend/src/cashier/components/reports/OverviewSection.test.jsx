// @vitest-environment jsdom
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import OverviewSection from "./OverviewSection";

const sales = {
  gross: 1345818.14, discount: 18940, returns: 42310.25, net: 1284567.89,
  invoices: 3214, pieces: 5876,
  rows: [{ date: "2026-12-24", net: 254000 }, { date: "2026-12-23", net: 231000 }],
};
const prevSales = { ...sales, net: 1102340.5, rows: [{ date: "2026-12-17", net: 196000 }] };
const profit = {
  revenue: 1284567.89, cost: 872267.49, grossProfit: 412300.4,
  expenses: 68450, netProfit: 343850.4, unitsWithoutCost: 0,
};
const payables = {
  total: 486250, overdue: 177250, dueNext7: 98750,
  buckets: [
    { key: "current", amount: 210000 },
    { key: "days_1_30", amount: 149350 },
    { key: "days_90_plus", amount: 27900 },
    { key: "no_due_date", amount: 99000 },
  ],
  suppliers: [{ id: "s1", name: "شركة النيل للملابس الجاهزة والمنسوجات القطنية", total: 300000 }],
};
const range = { since: "2026-12-18", until: "2026-12-24", days: 7 };
const prevRange = { since: "2026-12-11", until: "2026-12-17", days: 7 };

function render(props, lang = "ar") {
  return renderToStaticMarkup(
    <I18nProvider forceLang={lang}>
      <OverviewSection
        sales={sales} prevSales={prevSales} profit={profit} prevProfit={null}
        profitForbidden={false} payables={payables}
        topProducts={[{ id: "v1", name: "جاكيت شتوي مبطن فرو", detail: "أسود / XL", sku: "JK-1", qty: 412, revenue: 186420 }]}
        range={range} prevRange={prevRange} compare
        {...props}
      />
    </I18nProvider>,
  );
}

describe("OverviewSection (period summary)", () => {
  it("busy: hero net, net profit with basis, statement, payables, top items, chart", () => {
    const html = render({});
    expect(html).toContain("صافي المبيعات");
    expect(html).toContain("1.28");
    expect(html).toContain("صافي الربح");
    expect(html).toContain("قائمة الفترة");
    expect(html).toContain("تكلفة البضاعة المباعة");
    expect(html).toContain("مستحقات الموردين حسب العمر");
    expect(html).toContain("متأخرة أكثر من 90 يوم");
    expect(html).toContain("جاكيت شتوي");
    expect(html).toContain("ديسمبر");
    expect(html).toContain("16.5%");
  });
  it("profit forbidden: no fake zero, the gate is said out loud", () => {
    const html = render({ profit: null, profitForbidden: true });
    expect(html).toContain("الربح لصاحب المحل");
    expect(html).not.toContain("تكلفة البضاعة المباعة");
    expect(html).toContain("صافي المبيعات");
  });
  it("missing cost warns instead of flattering the profit", () => {
    const html = render({ profit: { ...profit, unitsWithoutCost: 237 } });
    expect(html).toContain("تنبيه تكلفة");
    expect(html).toContain("237");
  });
  it("english mode renders English chrome", () => {
    const html = render({}, "en");
    expect(html).toContain("Net sales");
    expect(html).toContain("Period statement");
    expect(html).toContain("Supplier payables by age");
  });
});
