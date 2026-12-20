// @vitest-environment jsdom
import React from "react";
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ColumnChart, Delta, RankedRows, SizeColourMatrix, buildCsv, fmtMoney, fmtPct, tierOf } from "./dense";

afterEach(cleanup);
const t = (key, opts) => {
  const fallbacks = {
    "analytics.delta.early": "المقارنة مبكرة بعد",
    "analytics.delta.vsPrevious": "عن الفترة السابقة",
    "analytics.delta.vsSameWeekday": "عن نفس اليوم الأسبوع اللي فات",
    "analytics.delta.points": "نقطة",
    "analytics.chart.oldest": "الأقدم",
    "analytics.chart.newest": "الأحدث",
    "analytics.chart.previous": "الفترة السابقة",
    "analytics.chart.empty": "لا يوجد بيانات للرسم ده.",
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
  it("no server delta renders nothing — caveat is stated once per page", () => {
    const { container } = render(<Delta delta={null} t={t} />);
    expect(container.textContent).toBe("");
  });

  it("gated server delta shows the difference alone, never a browser %", () => {
    // 15 orders: the old browser gate (10) showed a % here while the
    // overview withheld it under the owner's 20-order gate.
    const { container } = render(
      <Delta delta={{ delta_pct: null, delta_abs: "180.00", gated: true }} t={t} />);
    expect(container.textContent).not.toContain("%");
    expect(container.textContent).toContain("عن الفترة السابقة");
  });

  it("full shows arrow, server %, absolute and baseline words", () => {
    const { container } = render(
      <Delta delta={{ delta_pct: "18.0", delta_abs: "180.00", gated: false }} t={t} />);
    expect(container.textContent).toContain("+\u206618%\u2069");
    expect(container.textContent).toContain("عن الفترة السابقة");
  });

  it("returns up is red semantics with points", () => {
    const { container } = render(
      <Delta delta={{ delta_pct: null, delta_abs: "4.0", gated: false }}
        unit="pct" invert t={t} />);
    expect(container.textContent).toContain("نقطة");
    expect(container.querySelector(".text-red-600")).toBeTruthy();
  });
});

describe("SizeColourMatrix", () => {
  it("renders server cells as-is; a null rate shows no invented %", () => {
    const { container } = render(
      <SizeColourMatrix t={t} cells={[
        { size: "M", colour: "أسود", units_sold: 90, on_hand: 10, sell_through_pct: "90.0" },
        { size: "M", colour: "أبيض", units_sold: -2, on_hand: 10, sell_through_pct: null },
      ]} />);
    expect(container.textContent).toContain("90%");
    expect(container.textContent).toContain("—");
    expect(container.textContent).not.toContain("-25%");
  });

  it("null (unrecorded) and a typed «غير مسجل» size are separate rows", () => {
    const { container } = render(
      <SizeColourMatrix t={t} cells={[
        { size: null, colour: "أسود", units_sold: 3, on_hand: 1, sell_through_pct: "75.0" },
        { size: "غير مسجل", colour: "أسود", units_sold: 1, on_hand: 3, sell_through_pct: "25.0" },
      ]} />);
    // Both cells survive: neither overwrites the other in the Map.
    expect(container.textContent).toContain("75%");
    expect(container.textContent).toContain("25%");
    expect(container.querySelectorAll("tbody tr")).toHaveLength(2);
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
    for (const label of ["الخميس 3", "الجمعة 4", "السبت 5", "الأحد 6",
      "الاثنين 7", "الثلاثاء 8", "الأربعاء 9"]) {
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
    expect(container.textContent).toContain("الفترة السابقة");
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

describe("bidi-isolated money/percent (review2)", () => {
  it("wraps money and percent in LRI…PDI so Arabic text cannot reorder them", () => {
    expect(fmtPct(19.6)).toBe("\u206619.6%\u2069");
    const money = fmtMoney(450);
    expect(/^[\u2066\u2068]/.test(money)).toBe(true);
    expect(money.endsWith("\u2069")).toBe(true);
    expect(money).toContain("450");
    expect(fmtMoney(null)).toBe("—");
    expect(fmtPct(null)).toBe("—");
  });

  it("ranked rows are numbered", () => {
    const { container } = render(
      <RankedRows rows={[
        { label: "واتساب", barValue: 10, valueText: fmtMoney(10) },
        { label: "المحل", barValue: 5, valueText: fmtMoney(5) },
      ]} emptyText="فاضي" />);
    const items = container.querySelectorAll("li");
    expect(items[0].textContent).toContain("1");
    expect(items[1].textContent).toContain("2");
  });
});
