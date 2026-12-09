// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { normalizeAnalyticsResponse } from "@/lib/analyticsApi";
import { richPayload, sparsePayload } from "@/lib/analyticsFixture";

const { fetchMock } = vi.hoisted(() => ({ fetchMock: vi.fn() }));
vi.mock("@/lib/analyticsApi", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchAnalytics: fetchMock,
  fetchAnalyticsCards: fetchMock,
}));

const { default: AnalyticsDetail } = await import("./AnalyticsDetail");

function renderDetail(slug, payload = richPayload()) {
  fetchMock.mockResolvedValue(normalizeAnalyticsResponse(payload, "ar"));
  return render(
    <MemoryRouter initialEntries={[`/analytics/${slug}?period=7d`]}>
      <I18nProvider forceLang="ar">
        <Routes>
          <Route path="/analytics/:metricId" element={<AnalyticsDetail />} />
        </Routes>
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => { fetchMock.mockReset(); });
afterEach(cleanup);

describe("Analytics detail template", () => {
  it("net-sales: question, headline+related, chart, breakdowns, definition, ask, export", async () => {
    const { container } = renderDetail("net-sales");
    await waitFor(() => expect(container.textContent).toContain("184,250"));
    expect(container.textContent).toContain("بيزيد ولا بيقل؟");
    expect(container.textContent).toContain("إزاي بيتحسب؟");
    expect(container.textContent).toContain("بعد المرتجعات");
    const ask = screen.getByText(/اسأل المساعد/);
    expect(ask.closest("a").getAttribute("href")).toMatch(/^\/sales-assistant\?q=/);
    expect(screen.getByText("تصدير CSV")).toBeTruthy();
    expect(screen.getByText("تصدير صورة")).toBeTruthy();
    // Breakdown chip switches the table
    fireEvent.click(screen.getByText("حسب القناة"));
    await waitFor(() => expect(container.textContent).toContain("واتساب"));
    // Breadcrumb back preserves period
    expect(screen.getByText("التحليلات").closest("a").getAttribute("href"))
      .toBe("/analytics?period=7d");
  });

  it("size-colour: matrix heat cells show sold-of-total", async () => {
    const { container } = renderDetail("size-colour");
    await waitFor(() => expect(container.textContent).toContain("مقاس × لون"));
    expect(container.textContent).toContain("باع 120 من 150");
    expect(container.textContent).toContain("80%");
  });

  it("returns sparse: money + numerator/denominator, no rate headline", async () => {
    const { container } = renderDetail("returns", sparsePayload());
    await waitFor(() => expect(container.textContent).toContain("110"));
    expect(container.textContent).toContain("2 من 3 قطعة");
    expect(container.textContent).not.toContain("19.6%");
  });

  it("all 9 slugs render a headline", async () => {
    for (const slug of ["net-sales", "profit", "orders-aov", "returns", "channels",
      "products", "dead-stock", "size-colour", "busy-hours"]) {
      const { container, unmount } = renderDetail(slug);
      await waitFor(() => expect(container.querySelector("h1")).toBeTruthy());
      await waitFor(() => expect(container.textContent).toContain("إزاي بيتحسب؟"));
      unmount();
    }
  });
});
