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
  "المبيعات حسب القناة", "المرتجعات", "المتحرك والراكد",
  "أكثر المقاسات والألوان حركة", "الأكثر مبيعًا × الأكثر ربحًا", "ساعات الذروة والفريق"];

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
    for (const s of ["الفترة السابقة \u2068EGP 0\u2069", "متوسط فاتورة \u2068EGP 225\u2069", "130", "هامش \u206628.9%\u2069 بعد المرتجعات",
      "110", "\u206619.6%\u2069 من المبيعات", "34,140", "\u20660.9%\u2069 فقط يتحرك", "أفضل قناة", "المحل",
      "\u2066100%\u2069 من صافي قيمة البضاعة"]) {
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
    for (const s of ["بعد الخصومات والمرتجعات", "إجمالي بعد الخصم وقبل المرتجعات", "560", "خصومات", "صافي"]) {
      expect(text).toContain(s);
    }
    // Profit/orders rows.
    for (const s of ["هامش الربح", "تغطية التكلفة", "\u2066100%\u2069 من القطع", "ربح كل فاتورة", "65",
      "متوسط الفاتورة (صافي)", "قطع في الطلب", "1.5", "طلبات المحل (كاشير)", "طلبات غير الكاشير"]) {
      expect(text).toContain(s);
    }
    // Channels incl. zero canonical channels.
    for (const s of ["المحل (الكاشير)", "واتساب", "إنستجرام", "ماسنجر", "0%"]) {
      expect(text).toContain(s);
    }
    // Returns headline % + honest COD row.
    for (const s of ["19.6%", "قيمة المرتجعات", "1 من 3", "سبب غير مسجل", "رفض استلام", "لا يُسجَّل بعد"]) {
      expect(text).toContain(s);
    }
    // Sell-through + dead rows + weeks.
    for (const s of ["هودي بيج شتوي", "20%", "قميص كتان أبيض", "سديري شبك رصاصي", "15,400",
      "+10 أرصدة راكدة", "18,740", "أطول تغطية مخزون", "أكثر من سنة"]) {
      expect(text).toContain(s);
    }
    // Size/colour chips, winner M. Zero-movement chips are hidden (review3-a):
    // a "top mover" card must not parade XS/XL/أسود/أزرق at 0 pieces.
    for (const s of ["أبيض", "بيج", "1 قطعة", "10ص", "9م"]) {
      expect(text).toContain(s);
    }
    for (const s of ["XS", "XL"]) {
      expect(text).not.toContain(s);
    }
    // Best × profitable + busy/team.
    for (const s of ["الأكثر مبيعًا × الأكثر ربحًا", "يُباع كثيرًا", "يربح كثيرًا", "ربح \u2068EGP 130\u2069", "الكاشير", "2 فاتورة", "الفرع الرئيسي"]) {
      expect(text).toContain(s);
    }
    // Every card: meaning strip + period/n footer + ask link (prefill, no auto-send).
    expect(text.match(/اسأل عن هذا الرقم/g)).toHaveLength(9);
    expect(text).toContain("آخر ٣٠ يوم · من 2 عملية");
    const ask = [...container.querySelectorAll("a")]
      .find((a) => a.textContent === "اسأل عن هذا الرقم");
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
    expect(text).toContain("▲ \u206618%\u2069 عن الفترة السابقة");
    expect(text).toContain("أعلى قسم هامشًا");
    expect(text).toContain("المقاس مش مظبوط");
    expect(text).toContain("القناة الأكبر هي التي تستحق");
    expect([...container.querySelectorAll("section")]).toHaveLength(9);
  });

  it("period lives in the URL and refetches", async () => {
    fetchMock.mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    renderPage("/analytics?period=30d");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("30d", "ar", expect.anything()));
    fireEvent.click(screen.getAllByText("اليوم").find((el) => el.tagName === "BUTTON"));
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
    expect(container.textContent).not.toContain("اسأل عن هذا الرقم");
  });

  it("error state offers retry and recovers", async () => {
    fetchMock.mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValue(normalizeAnalyticsResponse(richPayload(), "ar"));
    const { container } = renderPage();
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /حاول مرة أخرى/ }));
    await waitFor(() => expect(container.textContent).toContain("184,250"));
  });
});
