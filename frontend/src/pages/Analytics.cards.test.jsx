// @vitest-environment jsdom
import React from "react";
import { vi as _vi } from "vitest";
_vi.setConfig({ testTimeout: 20000, hookTimeout: 20000 });
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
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

const { default: Analytics } = await import("./Analytics");

function renderPage(entry = "/analytics") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider forceLang="ar">
        <Analytics />
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => { fetchMock.mockReset(); });
afterEach(cleanup);

describe("Analytics overview redesign", () => {
  it("loading shows dense skeletons, never a fake zero", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    const { container } = renderPage();
    expect(container.querySelector("[aria-busy=true]")).toBeTruthy();
    expect(container.textContent).not.toContain("0 ج.م");
  });

  it("rich: answer sentence, insight chips, KPI strip, sections", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("184,250"));
    // Answer bar with measured change + n
    expect(container.textContent).toContain("أعلى 18%");
    expect(container.textContent).toContain("712");
    // Dead stock shows once (its module) — no duplicate insight chip.
    expect(container.textContent.match(/34,140/g)).toHaveLength(1);
    // KPI strip tiles + delta with absolute + baseline words
    for (const label of ["صافي المبيعات", "ربح البضاعة", "الطلبات", "متوسط الطلب", "المرتجعات"]) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(container.textContent).toContain("عن الفترة اللي فاتت");
    // Dense sections + two product lists + ageing
    for (const title of ["المبيعات", "المنتجات والمخزون", "الأكثر مبيعًا",
      "الأكثر ربحًا", "البضاعة الراكدة", "القنوات", "ساعات الزحمة"]) {
      expect(screen.getAllByText(title).length).toBeGreaterThan(0);
    }
    expect(container.textContent).toContain("راكد 90+ يوم");
    expect(container.textContent).toContain("باع 250 من 350");
    // No pies
    expect(container.querySelector("circle")).toBeNull();
  });

  it("sparse (net 450, orders 2, returns 110): counts and money, no % deltas/rankings", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(sparsePayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("450"));
    expect(container.textContent).toContain("عندك 2 طلب");
    expect(container.textContent).toContain("110");
    expect(container.textContent).toContain("225");
    // Small-n caveat once (answer bar), never repeated per card/module.
    expect(container.textContent).not.toContain("لسه بدري على المقارنة");
    expect(container.textContent).not.toContain("الترتيب هيبقى له معنى");
    expect(container.textContent.match(/أول 30 طلب/g)).toHaveLength(1);
    // Dead stock once; empty team module hidden; branch basis labelled.
    expect(container.textContent.match(/34,140/g)).toHaveLength(1);
    expect(screen.queryByText("الفريق")).toBeNull();
    expect(container.textContent).toContain("560");
    expect(container.textContent).toContain("قبل خصم المرتجعات");
    // Return rate % suppressed at sparse tier; numerator/denominator shown
    expect(container.textContent).toContain("2 من 3 قطعة");
    expect(container.textContent).not.toContain("19.6%");
    // Products + inventory pack as ONE masonry (density-3): separate
    // grid rows sized to the tallest card stranded 100px+ of empty
    // column under short cards live, even with items-start/self-start
    // (inside-card whitespace was 13px — the waste was below the card).
    const card = (title) => [...container.querySelectorAll("h3")]
      .find((el) => el.textContent === title).closest("section");
    const best = card("الأكثر مبيعًا");
    const size = card("المقاسات والألوان");
    const dead = card("البضاعة الراكدة");
    expect(best.parentElement.className).toContain("md:columns-2");
    expect(best.parentElement.className).toContain("xl:columns-3");
    expect(size.parentElement).toBe(best.parentElement);
    expect(dead.parentElement).toBe(best.parentElement);
    for (const c of [best, size, dead]) {
      expect(c.className).toContain("break-inside-avoid");
      expect(c.className).toContain("mb-3");
    }
    // Channels packs with the sales cards (density-4): beside the tall
    // chart a 1-row channels card stranded 126px of empty column live.
    const channels = card("القنوات");
    expect(channels.parentElement.className).toContain("md:columns-2");
    expect(channels.parentElement.className).toContain("lg:columns-3");
    expect(channels.className).toContain("break-inside-avoid");
    expect(card("حسب الفرع").parentElement).toBe(channels.parentElement);
    const chart = [...container.querySelectorAll("h3")]
      .find((el) => el.textContent.includes("آخر")).closest("section");
    expect(chart.className).not.toContain("lg:col-span-2");
    expect(chart.parentElement).not.toBe(channels.parentElement);
    // All 7 chart days labelled on the axis.
    for (const label of ["الخميس 3", "الأربع 9"]) {
      expect(container.textContent).toContain(label);
    }
  });

  it("dead stock single ageing band: value shown once, band label kept", async () => {
    const payload = sparsePayload();
    payload.cards.dead_stock = { ...payload.cards.dead_stock, value: "34140.00", n: 100,
      ageing_bands: [{ band: "never_sold", units: 100, value_at_cost: "34140.00" }] };
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(payload, "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("34,140"));
    // Headline only — the single band row repeated value + pieces verbatim.
    expect(container.textContent.match(/34,140/g)).toHaveLength(1);
    expect(container.textContent.match(/100 قطعة/g)).toHaveLength(1);
    expect(container.textContent).toContain("ما اتباعش خالص");
  });

  it("period lives in the URL and refetches", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    renderPage("/analytics?period=30d");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("30d", "ar", expect.anything()));
    fireEvent.click(screen.getByText("النهارده"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("today", "ar", expect.anything()));
  });

  it("KPI tile switches the main chart", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("184,250"));
    fireEvent.click(screen.getAllByText("الطلبات")[0].closest("button"));
    await waitFor(() => expect(container.textContent).toContain("الطلبات — آخر ٧ أيام"));
  });

  it("error state offers retry and recovers", async () => {
    fetchMock.mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    fireEvent.click(screen.getByText(/إعادة|حاول|Retry/));
    await waitFor(() => expect(container.textContent).toContain("184,250"));
  });
});
