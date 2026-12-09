// @vitest-environment jsdom
import React from "react";
import { vi as _vi } from "vitest";
_vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 });
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { normalizeCardsResponse } from "@/lib/analyticsApi";

const { fetchMock } = vi.hoisted(() => ({ fetchMock: vi.fn() }));
vi.mock("@/lib/analyticsApi", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchAnalyticsCards: fetchMock,
}));

const { default: Analytics } = await import("./Analytics");

const RICH = normalizeCardsResponse({
  freshness: "2026-12-09T08:30:00Z",
  items: [
    { id: "net_sales", value: 98400, unit: "currency", n: 412, comparison: { delta_pct: 13.1 },
      definition: "بعد الخصومات والمرتجعات", freshness: "2026-12-09T08:30:00Z",
      series: [{ label: "أسبوع ١", value: 21000 }, { label: "أسبوع ٤", value: 27000 }] },
    { id: "gross_profit", value: 31200, unit: "currency", secondary_value: 31.7, secondary_unit: "percent",
      n: 412, coverage: 62, warnings: [{ code: "cost_coverage_low" }],
      series: [{ label: "أسبوع ١", value: 7000 }] },
    { id: "channel_split", value: 45, unit: "percent", n: 412,
      rows: [{ label: "الكاشير", value: 44280 }, { label: "واتساب", value: 34000 }, { label: "إنستجرام", value: 20120 }] },
  ],
}, "ar");

function renderPage() {
  return render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <Analytics />
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => { fetchMock.mockReset(); });
afterEach(cleanup);

describe("Analytics cards page", () => {
  it("loading shows skeletons, never a fake zero", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    const { container } = renderPage();
    expect(container.querySelector("[aria-busy=true]").querySelectorAll(".animate-pulse")).toHaveLength(7);
    expect(container.textContent).not.toContain("0 ج.م");
  });

  it("renders seven cards; missing metrics teach instead of inventing", async () => {
    fetchMock.mockResolvedValue(RICH);
    const { container } = renderPage();
    await waitFor(() => expect(screen.getByText("صافي المبيعات")).toBeTruthy());
    for (const title of ["الربح والهامش", "الطلبات ومتوسط الفاتورة", "اللي بيتحرك والراكد",
      "المرتجعات", "المبيعات حسب القناة", "أكتر مقاس ولون بيتحركوا"]) {
      expect(screen.getByText(title)).toBeTruthy();
    }
    expect(container.textContent).toContain("سجّل كل مرتجع وسببه");
    expect(container.textContent).toContain("الربح تقريبي");
    expect(screen.getAllByText("اسأل عن ده")).toHaveLength(7);
  });

  it("period selector refetches with the chosen period", async () => {
    fetchMock.mockResolvedValue(RICH);
    renderPage();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("30d", "ar"));
    fireEvent.click(screen.getByText("آخر ٧ أيام"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("7d", "ar"));
  });

  it("error state offers retry and recovers", async () => {
    fetchMock.mockRejectedValueOnce(new Error("boom")).mockResolvedValue(RICH);
    renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    fireEvent.click(screen.getByText(/إعادة|حاول|Retry/));
    await waitFor(() => expect(screen.getByText("صافي المبيعات")).toBeTruthy());
  });
});
