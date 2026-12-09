// @vitest-environment jsdom
import React from "react";
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ColumnChart, Delta, buildCsv, tierOf } from "./dense";

afterEach(cleanup);
const t = (key, opts) => {
  const fallbacks = {
    "analytics.delta.early": "لسه بدري على المقارنة",
    "analytics.delta.vsPrevious": "عن الفترة اللي فاتت",
    "analytics.delta.vsSameWeekday": "عن نفس اليوم الأسبوع اللي فات",
    "analytics.delta.points": "نقطة",
    "analytics.chart.oldest": "الأقدم",
    "analytics.chart.newest": "الأحدث",
    "analytics.chart.previous": "الفترة اللي فاتت",
    "analytics.chart.empty": "لسه مفيش بيانات للرسم ده.",
  };
  if (opts && typeof opts === "object" && opts._fallback) return opts._fallback;
  return fallbacks[key] || key;
};

describe("tierOf", () => {
  it("sparse tiers at 0 / 1-9 / 10-29 / 30+", () => {
    expect(tierOf(0)).toBe("empty");
    expect(tierOf(2)).toBe("sparse");
    expect(tierOf(9)).toBe("sparse");
    expect(tierOf(10)).toBe("growing");
    expect(tierOf(29)).toBe("growing");
    expect(tierOf(30)).toBe("full");
  });
});

describe("Delta", () => {
  it("sparse suppresses the percentage", () => {
    const { container } = render(
      <Delta current={450} previous={0} orders={2} prevOrders={0} t={t} />);
    expect(container.textContent).toContain("لسه بدري على المقارنة");
    expect(container.textContent).not.toContain("%");
  });

  it("full shows arrow, %, absolute and baseline words", () => {
    const { container } = render(
      <Delta current={1180} previous={1000} orders={100} prevOrders={90} t={t} />);
    expect(container.textContent).toContain("+18%");
    expect(container.textContent).toContain("عن الفترة اللي فاتت");
  });

  it("returns up is red semantics with points", () => {
    const { container } = render(
      <Delta current={12} previous={8} unit="pct" invert orders={100} prevOrders={90} t={t} />);
    expect(container.textContent).toContain("نقطة");
    expect(container.querySelector(".text-red-600")).toBeTruthy();
  });
});

describe("ColumnChart", () => {
  it("time axis LTR with endpoint labels and dashed comparison", () => {
    const { container } = render(
      <ColumnChart t={t} height={200}
        points={[{ label: "الأربع 3", date: "2026-12-03", value: 100, orders: 4 },
                 { label: "الخميس 4", date: "2026-12-04", value: 200, orders: 8 }]}
        prevValues={[80, 150]} />);
    expect(container.textContent).toContain("الأقدم");
    expect(container.textContent).toContain("الأحدث");
    expect(container.querySelector("polyline")).toBeTruthy();
  });
});

describe("buildCsv", () => {
  it("burns title, period and basis into the export", () => {
    const csv = buildCsv({
      title: "صافي المبيعات", periodLabel: "آخر ٧ أيام", basis: "بعد المرتجعات",
      headers: ["الاسم", "القيمة"], rows: [["واتساب", "86,000 ج.م"]],
    });
    expect(csv).toContain("صافي المبيعات");
    expect(csv).toContain("آخر ٧ أيام");
    expect(csv).toContain("بعد المرتجعات");
    expect(csv).toContain("واتساب");
  });
});
