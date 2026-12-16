// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import MetricCard from "./MetricCard";
import { I18nProvider } from "@/lib/i18n";

afterEach(cleanup);

function renderCard(metric, chart = "line") {
  return render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <MetricCard metric={metric} chart={chart} periodLabel="آخر ٣٠ يوم" />
      </I18nProvider>
    </MemoryRouter>,
  );
}

const base = {
  id: "net_sales", value: 98400, secondaryValue: null, unit: "currency",
  secondaryUnit: null, n: 412, coverage: null,
  comparison: { value: 87000, deltaPct: 13.1, deltaAbs: 11400, label: null },
  definition: "صافي المبيعات بعد الخصومات والمرتجعات.",
  headline: null, freshness: "2026-12-09T08:30:00Z",
  points: [{ label: "أسبوع ١", value: 21000 }, { label: "أسبوع ٢", value: 26000 }],
  warnings: [], insufficient: null,
};

describe("MetricCard", () => {
  it("answer in words first, then value, comparison, n, period, freshness", () => {
    const { container } = renderCard(base);
    const text = container.textContent;
    expect(text).toContain("بعت بمبلغ");
    expect(text).toContain("13.1%");
    expect(text).toContain("مقارنة بالفترة السابقة");
    expect(text).toContain("آخر ٣٠ يوم");
    expect(text).toContain("آخر تحديث");
    // headline precedes the big number in document order
    expect(text.indexOf("بعت بمبلغ")).toBeLessThan(text.indexOf("13.1%"));
  });

  it("definition is hidden until tapped", () => {
    renderCard(base);
    expect(screen.queryByText(base.definition)).toBeNull();
    fireEvent.click(screen.getByLabelText("ماذا يعني هذا الرقم؟"));
    expect(screen.getByText(base.definition)).toBeTruthy();
  });

  it("ask-about hands the question to the assistant route", () => {
    renderCard(base);
    const link = screen.getByText("اسأل عن هذا الرقم").closest("a");
    expect(link.getAttribute("href")).toMatch(/^\/sales-assistant\?q=/);
    expect(decodeURIComponent(link.getAttribute("href"))).toContain("مبيعاتي");
  });

  it("insufficient data teaches what to record and shows no number", () => {
    const { container } = renderCard({
      ...base, id: "gross_profit", value: null, n: null, comparison: null,
      points: [], insufficient: { reason: null, teach: null },
    }, "bar");
    expect(container.textContent).toContain("لا توجد بيانات كافية");
    expect(container.textContent).toContain("سجّل تكلفة كل منتج");
    expect(container.querySelector("[role=img]")).toBeNull(); // no chart, icons aside
  });

  it("Arabic card is RTL so the title aligns with the body", () => {
    const { container } = renderCard(base);
    expect(container.querySelector("section").getAttribute("dir")).toBe("rtl");
  });

  it("coverage and warnings render inline (low cost coverage)", () => {
    const { container } = renderCard({
      ...base, id: "gross_profit", coverage: 62,
      warnings: [{ code: "cost_coverage_low", message: null }],
    }, "bar");
    expect(container.textContent).toContain("62");
    expect(container.textContent).toContain("الربح تقريبي");
  });
});

describe("MetricCard basis label", () => {
  it("payload basis_label is visible on the card, not behind the definition tap", () => {
    renderCard({ ...base, id: "orders_aov", basisLabel: "متوسط الفاتورة قبل المرتجعات", basis: null });
    const el = screen.getByTestId("metric-basis");
    expect(el.textContent).toBe("متوسط الفاتورة قبل المرتجعات");
    expect(el.closest("section")).toBeTruthy();
  });

  it("a bare basis code is translated via i18n; no basis, no label invented", () => {
    const { unmount } = renderCard({ ...base, basisLabel: null, basis: "gross" });
    expect(screen.getByTestId("metric-basis").textContent).toBe("قبل خصم المرتجعات");
    unmount();
    renderCard({ ...base, basisLabel: null, basis: null });
    expect(screen.queryByTestId("metric-basis")).toBeNull();
  });
});
