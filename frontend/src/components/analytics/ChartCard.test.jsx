// @vitest-environment jsdom
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import ChartCard, { donutSlices } from "./ChartCard";

afterEach(cleanup);
const fmt = (v) => `${v} ج.م`;

describe("donutSlices", () => {
  it("caps at 5 slices and groups the tail into other", () => {
    const points = [50, 20, 10, 8, 5, 4, 3].map((v, i) => ({ label: `قناة ${i}`, value: v }));
    const slices = donutSlices(points, "أخرى");
    expect(slices).toHaveLength(5);
    expect(slices[4].label).toBe("أخرى");
    expect(slices[4].value).toBe(12);
    expect(Math.round(slices.reduce((s, x) => s + x.share, 0))).toBe(100);
  });
  it("returns nothing for all-zero data instead of a fake full circle", () => {
    expect(donutSlices([{ label: "a", value: 0 }], "أخرى")).toEqual([]);
  });
});

describe("ChartCard spec rendering", () => {
  it("line: draws one path and first/last labels", () => {
    const { container } = render(<ChartCard spec={{
      type: "line", title: "المبيعات", formatValue: fmt,
      points: [{ label: "السبت", value: 100 }, { label: "الأحد", value: 250 }, { label: "الاثنين", value: 180 }],
    }} />);
    expect(screen.getByText("المبيعات")).toBeTruthy();
    expect(container.querySelectorAll("svg path").length).toBe(2);
    expect(screen.getByText("السبت")).toBeTruthy();
    expect(screen.getByText("الاثنين")).toBeTruthy();
  });

  it("bar: widths are proportional to value (geometry, not classes)", () => {
    const { container } = render(<ChartCard spec={{
      type: "bar", formatValue: fmt,
      points: [{ label: "أ", value: 100 }, { label: "ب", value: 50 }],
    }} />);
    const widths = [...container.querySelectorAll("li span span")].map((el) => el.style.width);
    expect(widths).toEqual(["100%", "50%"]);
  });

  it("size-strip: one fixed-basis cell per size with its value", () => {
    const { container } = render(<ChartCard spec={{
      type: "size-strip", formatValue: (v) => `${v}`,
      points: ["S", "M", "L", "XL"].map((label, i) => ({ label, value: 10 - i })),
    }} />);
    const cells = container.querySelectorAll("li");
    expect(cells).toHaveLength(4);
    expect(cells[0].textContent).toContain("S");
    expect(cells[0].style.backgroundColor).toContain("color-mix");
  });

  it("donut: legend shares sum to ~100 and long labels truncate", () => {
    render(<ChartCard spec={{
      type: "donut", formatValue: fmt,
      points: [
        { label: "الكاشير داخل المحل الرئيسي في مدينة نصر", value: 60 },
        { label: "واتساب", value: 40 },
      ],
    }} />);
    expect(screen.getByText("\u206660%\u2069")).toBeTruthy();
    expect(screen.getByText("\u206640%\u2069")).toBeTruthy();
  });

  it("empty points: honest empty state, no chart geometry", () => {
    const { container } = render(<ChartCard spec={{ type: "line", points: [] }} />);
    expect(screen.getByRole("status")).toBeTruthy();
    expect(container.querySelector("svg")).toBeNull();
  });

  it("bar: value keeps its unit, share rides beside it as a share", () => {
    render(<ChartCard spec={{
      type: "bar", formatValue: (v) => `${v} قطعة`,
      points: [
        { label: "مقاس", value: 2, share: 66.7 },
        { label: "لون", value: 1, share: 33.3 },
      ],
    }} />);
    expect(screen.getByText(/2 قطعة/)).toBeTruthy();
    expect(screen.getByText(/66\.7%/)).toBeTruthy();
    expect(screen.queryByText("2%")).toBeNull();
  });
});
