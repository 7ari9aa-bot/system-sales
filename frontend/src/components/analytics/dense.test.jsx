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
  it("sparse renders nothing — caveat is stated once per page, not per tile", () => {
    const { container } = render(
      <Delta current={450} previous={0} orders={2} prevOrders={0} t={t} />);
    expect(container.textContent).toBe("");
  });

  it("full shows arrow, %, absolute and baseline words", () => {
    const { container } = render(
      <Delta current={1180} previous={1000} orders={100} prevOrders={90} t={t} />);
    expect(container.textContent).toContain("+\u206618%\u2069");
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
  it("≤14 points: every day labelled under its bar, not endpoints only", () => {
    const points = Array.from({ length: 7 }, (_, i) => ({
      label: `يوم ${3 + i} ديسمبر`, date: `2026-12-0${3 + i}`,
      value: i === 6 ? 450 : 0, orders: i === 6 ? 2 : 0 }));
    const { container } = render(
      <ColumnChart t={t} height={140} lang="ar" points={points} prevValues={[]} />);
    // 2026-12-03 is a Thursday; all 7 weekday+day labels present.
    for (const label of ["الخميس 3", "الجمعة 4", "السبت 5", "الحد 6",
      "الاتنين 7", "التلات 8", "الأربع 9"]) {
      expect(container.textContent).toContain(label);
    }
    expect(container.textContent).not.toContain("الأقدم");
  });

  it(">14 points: endpoint labels + dashed comparison legend", () => {
    const points = Array.from({ length: 30 }, (_, i) => ({
      label: `نوفمبر ${i + 1}`, date: `2026-11-${String(i + 1).padStart(2, "0")}`,
      value: 100 + i, orders: 4 }));
    const { container } = render(
      <ColumnChart t={t} height={200} lang="ar" points={points}
        prevValues={points.map(() => 80)} />);
    expect(container.textContent).toContain("الأقدم");
    expect(container.textContent).toContain("الأحدث");
    expect(container.textContent).toContain("الفترة اللي فاتت");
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
