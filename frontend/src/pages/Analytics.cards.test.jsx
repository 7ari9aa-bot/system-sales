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

function renderPage(entry = "/analytics?period=30d", lang = "ar") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider forceLang={lang}>
        <Analytics />
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => { fetchMock.mockReset(); });
afterEach(cleanup);

const CARD_TITLES = ["صافي المبيعات", "الربح والهامش", "الطلبات ومتوسط الفاتورة",
  "المبيعات حسب القناة", "المرتجعات", "اللي بيتحرك والراكد",
  "أكتر مقاس ولون بيتحركوا", "الأكثر مبيعًا × الأكثر ربحًا", "ساعات الزحمة والفريق"];

describe("Analytics overview — approved dense prototype", () => {
  it("loading shows KPI/card skeletons, never a fake zero", () => {
    fetchMock.mockImplementation(() => new Promise(() => {}));
    const { container } = renderPage();
    expect(container.querySelector("[aria-busy=true]")).toBeTruthy();
    expect(container.textContent).not.toContain("0 ج.م");
  });

  it("sparse = live truth on unified basis: 6 KPIs + 9 dense cards, no banner/chart/sections", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(sparsePayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("450"));
    const text = container.textContent;
    // KPI row (prototype): net/prev, orders/AOV, profit/margin-after-returns,
    // returns/%, dead/moving, best channel/share.
    for (const s of ["الفترة اللي فاتت EGP 0", "متوسط فاتورة EGP 225", "130", "هامش 28.9% بعد المرتجعات",
      "110", "19.6% من المبيعات", "34,140", "0.9% بس بيتحرك", "أفضل قناة", "المحل",
      "100% من الصافي"]) {
      expect(text).toContain(s);
    }
    // 9 cards, prototype spans: net 6, profit/orders 3, rest 4.
    const cards = [...container.querySelectorAll("section")];
    expect(cards).toHaveLength(9);
    expect(cards[0].className).toContain("lg:col-span-6");
    expect(cards[1].className).toContain("lg:col-span-3");
    expect(cards[2].className).toContain("lg:col-span-3");
    for (const c of cards.slice(3)) expect(c.className).toContain("lg:col-span-4");
    for (const title of CARD_TITLES) expect(text).toContain(title);
    // Net breakdown + basis note; discounts memo row.
    for (const s of ["بعد الخصومات والمرتجعات", "إجمالي قبل المرتجعات", "560", "خصومات", "صافي"]) {
      expect(text).toContain(s);
    }
    // Profit/orders rows.
    for (const s of ["هامش الربح", "تغطية التكلفة", "100% من القطع", "ربح كل فاتورة", "65",
      "متوسط الفاتورة (صافي)", "قطع في الطلب", "1.5", "فواتير كاشير", "أونلاين"]) {
      expect(text).toContain(s);
    }
    // Channels incl. zero canonical channels.
    for (const s of ["المحل (الكاشير)", "واتساب", "إنستجرام", "ماسنجر", "0%"]) {
      expect(text).toContain(s);
    }
    // Returns headline % + honest COD row.
    for (const s of ["19.6%", "قيمة المرتجعات", "1 من 3", "سبب غير مسجل", "رفض استلام", "مش بيتسجل لسه"]) {
      expect(text).toContain(s);
    }
    // Sell-through + dead rows + weeks.
    for (const s of ["هودي بيج شتوي", "20%", "قميص كتان أبيض", "سديري شبك رصاصي", "15,400",
      "+10 أرصدة راكدة", "18,740", "أسابيع تغطية", "أكتر من سنة"]) {
      expect(text).toContain(s);
    }
    // Size/colour chips, winner M.
    for (const s of ["XS", "XL", "أبيض", "أسود", "بيج", "أزرق", "1 قطعة"]) {
      expect(text).toContain(s);
    }
    // Best × profitable + busy/team.
    for (const s of ["بيتباع كتير", "بيكسب كتير", "ربح EGP 130", "الكاشير", "2 فاتورة", "الفرع الرئيسي"]) {
      expect(text).toContain(s);
    }
    // Every card: meaning strip + period/n footer + ask link (prefill, no auto-send).
    expect(text.match(/اسأل عن ده/g)).toHaveLength(9);
    expect(text).toContain("آخر ٣٠ يوم · من 2 عملية");
    const ask = [...container.querySelectorAll("a")]
      .find((a) => a.textContent === "اسأل عن ده");
    expect(ask.getAttribute("href")).toContain("/sales-assistant?q=");
    // Detail links kept.
    const hrefs = [...container.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    for (const slug of ["net-sales", "profit", "orders-aov", "channels", "returns",
      "dead-stock", "size-colour", "products", "busy-hours"]) {
      expect(hrefs.some((h) => h?.startsWith(`/analytics/${slug}?period=30d`))).toBe(true);
    }
    // Removed 4-layer layout: no answer banner, no sections, no empty-state cards.
    expect(text).not.toContain("مفيش بيانات كفاية");
    expect(text).not.toContain("المنتجات والمخزون");
    expect(container.querySelector("circle")).toBeNull();
  });

  it("rich: delta KPI, top category, reason shares, multi-channel meaning", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("184,250"));
    const text = container.textContent;
    expect(text).toContain("▲ 18% عن الفترة اللي فاتت");
    expect(text).toContain("أعلى قسم هامشًا");
    expect(text).toContain("المقاس مش مظبوط");
    expect(text).toContain("القناة الأكبر هي اللي تستاهل");
    expect([...container.querySelectorAll("section")]).toHaveLength(9);
  });

  it("period lives in the URL and refetches", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    renderPage("/analytics?period=30d");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("30d", "ar", expect.anything()));
    fireEvent.click(screen.getAllByText("النهارده").find((el) => el.tagName === "BUTTON"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("today", "ar", expect.anything()));
  });

  it("english mode: prototype structure, no Arabic chrome", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(sparsePayload(), "en"));
    const { container } = renderPage("/analytics?period=30d", "en");
    await waitFor(() => expect(container.textContent).toContain("Net sales"));
    for (const s of ["Profit and margin", "Sales by channel", "Busy hours and team",
      "Ask about this", "Dead stock at cost"]) {
      expect(container.textContent).toContain(s);
    }
    expect(container.textContent).not.toContain("اسأل عن ده");
  });

  it("error state offers retry and recovers", async () => {
    fetchMock.mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    fireEvent.click(screen.getByText(/إعادة|حاول|Retry/));
    await waitFor(() => expect(container.textContent).toContain("184,250"));
  });

  it("NO-GAPS: one hairline-divided surface, no floating rounded cards", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(sparsePayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(container.textContent).toContain("450"));
    // KPI strip + panel grid are the divided containers; panels/KPIs are
    // square cells inside them (geometry: gap 1px hairline, pad 12px).
    expect(container.querySelector(".an-wrap")).toBeTruthy();
    expect(container.querySelectorAll(".an-kpis .an-kpi")).toHaveLength(6);
    expect(container.querySelectorAll(".an-grid > section.an-panel")).toHaveLength(9);
    expect(container.innerHTML).not.toContain("rounded-xl");
    expect(container.innerHTML).not.toContain("gap-2.5");
  });
});
