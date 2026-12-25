// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ar from "@/lib/i18n/ar";
import en from "@/lib/i18n/en";
import { CHANNEL_KEYS, KIND_KEYS } from "./format";

const { apiCachedMock, accessMock, usageMock } = vi.hoisted(() => ({
  apiCachedMock: vi.fn(),
  accessMock: vi.fn(),
  usageMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({
  apiCached: apiCachedMock,
  peekCache: () => null,
  subscribeCache: () => () => {},
  isWorkspaceUnavailableError: (error) => Boolean(error?.workspaceUnavailable),
}));
vi.mock("@/lib/realtimeHub", () => ({ subscribeRealtime: () => () => {} }));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));
vi.mock("@/hooks/useUsageSummary", () => ({ default: usageMock }));

import Homepage, { HomepageView } from "./Homepage";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const BUSY = {
  as_of: "2026-12-24T15:20:00Z",
  timezone: "Africa/Cairo",
  currency: "EGP",
  business_date: "2026-12-24",
  first_day: false,
  today: {
    gross: "1370951.00",  // net + refunded: the equation reconciles
    refunded: "86000.00",
    net: "1284951.00",
    orders: 1842,
    aov: "697.00",
    previous_same_time_net: "1367000.00",
    delta_pct: -6,
    hourly: [
      { hour: 10, gross: "40000.00", refunded: "0.00", net: "38000.00", orders: 60 },
      { hour: 16, gross: "190000.00", refunded: "4000.00", net: "186000.00", orders: 260 },
      { hour: 17, gross: "150000.00", refunded: "8000.00", net: "142000.00", orders: 200 },
    ],
    channels: [
      { channel: "pos", orders: 1197, net: "900000.00" },
      { channel: "whatsapp", orders: 294, net: "200000.00" },
      { channel: "instagram", orders: 203, net: "120000.00" },
      { channel: "web", orders: 148, net: "64951.00" },
    ],
  },
  shift: {
    open_count: 1,
    sessions: [
      {
        id: "s1",
        opened_at: "2026-12-24T08:02:00Z",
        cashier_name: "محمود عبد الفتاح",
        register_name: "الكاشير الرئيسي",
      },
    ],
    cash_in: "176200.00",
    cash_out: "52800.00",
  },
  dues: {
    supplier: {
      total: "294000.00",
      overdue: "0.00",
      near_total: "294000.00",
      no_due_date_total: "0.00",
      documents: [
        {
          id: "d1",
          number: "INV-9",
          supplier_name: "شركة النيل للملابس الجاهزة",
          balance: "294000.00",
          due_date: "2026-12-25",
          days_overdue: 0,
        },
      ],
    },
    customer: {
      total_owed: "120000.00",
      overdue_amount: "0.00",
      due_next_7_days: "86300.00",
      near_total: "86300.00",
      unscheduled_amount: "33700.00",
      items: [
        {
          customer_id: "c1",
          customer_name: "أحمد سمير",
          remaining: "86300.00",
          due_date: "2026-12-27",
          overdue: false,
        },
      ],
    },
  },
  sizes: {
    low: 3,
    out: 1,
    rows: [
      {
        variant_id: "v1",
        product_name: "هودي أسود",
        size: "L",
        color: "أسود",
        on_hand: 0,
        sold_7d: 21,
        revenue_7d: "42000.00",
        incoming: 40,
        status: "out",
      },
      {
        variant_id: "v2",
        product_name: "جاكيت جينز",
        size: "M",
        color: "أزرق",
        on_hand: 2,
        sold_7d: 9,
        revenue_7d: "27000.00",
        incoming: 0,
        status: "low",
      },
    ],
  },
  incoming: {
    total_pieces: 120,
    orders: [
      {
        id: "p1",
        number: "PO-1",
        supplier_name: "شركة النيل",
        status: "ordered",
        expected_at: "2026-12-25",
        total: "180000.00",
        pieces: 120,
        received_pieces: 0,
      },
    ],
  },
  timeline: [
    { at: "2026-12-24T15:02:00Z", kind: "sale", amount: "18450.00", label: "INV-1842" },
    { at: "2026-12-24T14:47:00Z", kind: "receipt", amount: "60000.00", label: "GR-7" },
  ],
};

const USAGE = {
  days: 24,
  totals: { cost: "212.00", tokens_in: 900000, tokens_out: 300000 },
  error: "",
  retry: vi.fn(),
};

function renderView(data = BUSY, lang = "ar", props = {}) {
  return render(
    <MemoryRouter>
      <I18nProvider forceLang={lang}>
        <HomepageView data={data} usage={USAGE} showAssistant onRetryUsage={vi.fn()} {...props} />
      </I18nProvider>
    </MemoryRouter>,
  );
}

describe("homepage command centre", () => {
  it("renders the busy day: hero, shift, chart, rows, no alerts or messages card", () => {
    const { container } = renderView();
    const text = container.textContent;
    expect(text).toContain("مركز قيادة المحل");
    expect(text).toContain("1.28");
    expect(text).toContain("مليون\u00A0ج.م");
    expect(text).toContain("أقل 6% من أمس");
    // Equation cells reconcile: sales - returns = net. Exchange is
    // already inside those sums; expenses/drawer-out double-counted.
    for (const cell of ["مبيعات", "مرتجع", "= الصافي"]) expect(text).toContain(cell);
    expect(text).not.toContain("استبدال");
    expect(text).not.toContain("مصروفات");
    expect(text).not.toContain("عهدة الافتتاح");
    expect(text).toContain("في نفس الوقت (17:20)");
    expect(text).toContain("الوردية مفتوحة");
    expect(text).toContain("شحنة مؤكدة");
    expect(text).toContain("176.2");
    expect(text).toContain("محمود عبد الفتاح");
    expect(text).toContain("المقاسات اللي بتتحرك");
    expect(text).toContain("نافد");
    expect(text).toContain("المستحقات القريبة");
    expect(text).toContain("الوارد القادم");
    expect(text).toContain("الكاشير والقنوات اليوم");
    expect(text).toContain("المساعد والتسويق");
    expect(text).toContain("خط اليوم");
    expect(text).not.toContain("يحتاج انتباه");
    expect(text).not.toContain("رسائل غير مقروءة");
    expect(container.querySelector('[dir="rtl"]')).toBeTruthy();
    expect(screen.getByRole("link", { name: /بيع جديد/ }).getAttribute("href")).toBe("/cashier/pos");
    expect(screen.getByRole("link", { name: /تسجيل توريد/ }).getAttribute("href")).toBe("/cashier/purchases");
  });

  it("opens the hero drawer with the exact figure, traps focus, Escape returns focus", async () => {
    renderView();
    const hero = screen.getAllByRole("button", { name: /صافي مبيعات اليوم/ })[0];
    hero.focus();
    fireEvent.click(hero);
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("1,284,951\u00A0ج.م");
    expect(dialog.textContent).toContain("1,367,000\u00A0ج.م");
    const close = screen.getByRole("button", { name: "إغلاق" });
    await waitFor(() => expect(document.activeElement).toBe(close));
    const goLink = screen.getByRole("link", { name: "فتح سجل المبيعات" });
    expect(goLink.getAttribute("href")).toBe("/cashier/sales");
    goLink.focus();
    fireEvent.keyDown(dialog, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(hero);
  });

  it("surfaces problems inside their natural cards", () => {
    const problem = structuredClone(BUSY);
    problem.dues.supplier.overdue = "294000.00";
    problem.dues.supplier.documents[0].days_overdue = 3;
    problem.incoming.orders[0].expected_at = "2026-12-23";
    const { container } = renderView(problem);
    expect(container.textContent).toContain("متأخر 3 يوم");
    expect(container.textContent).toContain("توريد متأخر");
    expect(container.querySelectorAll(".hp-card.is-problem").length).toBeGreaterThanOrEqual(3);
  });

  it("first day shows first steps, never zeros", () => {
    const first = structuredClone(BUSY);
    first.first_day = true;
    first.today = { ...first.today, gross: "0.00", refunded: "0.00", net: "0.00", orders: 0, aov: "0.00", delta_pct: null, hourly: [], channels: [] };
    first.shift = { open_count: 0, sessions: [], cash_in: "0.00", cash_out: "0.00" };
    first.dues = { supplier: null, customer: null };
    first.sizes = { low: 0, out: 0, rows: [] };
    first.incoming = { total_pieces: 0, orders: [] };
    first.timeline = [];
    const { container } = renderView(first);
    const text = container.textContent;
    expect(text).toContain("أول عملية بيع");
    expect(text).toContain("افتح أول وردية");
    expect(text).toContain("سجّل أول توريد");
    expect(text).not.toContain("0\u00A0ج.م");
    expect(text).not.toContain("فاتورة اليوم");
  });

  it("hides null permission sections and reflows", () => {
    const restricted = { ...structuredClone(BUSY), shift: null, dues: null, sizes: null, incoming: null };
    const { container } = renderView(restricted, "ar", { showAssistant: false });
    const text = container.textContent;
    expect(text).not.toContain("الوردية والخزنة");
    expect(text).not.toContain("المستحقات القريبة");
    expect(text).not.toContain("المساعد والتسويق");
    expect(container.querySelector(".hp-row-hero.is-single")).toBeTruthy();
    expect(text).toContain("الكاشير والقنوات اليوم");
  });

  it("without finance:read the money cards are absent, operations stay", () => {
    const staff = structuredClone(BUSY);
    staff.today = {
      ...staff.today,
      gross: null, refunded: null, net: null, aov: null,
      previous_same_time_net: null, delta_pct: null,
      hourly: staff.today.hourly.map((row) => ({ ...row, gross: null, refunded: null, net: null })),
      channels: staff.today.channels.map((row) => ({ ...row, net: null })),
    };
    staff.shift = { ...staff.shift, cash_in: null, cash_out: null };
    staff.dues = { supplier: null, customer: staff.dues.customer };
    staff.incoming = null;
    staff.sizes.rows = staff.sizes.rows.map((row) => ({ ...row, revenue_7d: null }));
    staff.timeline = staff.timeline.map((event) => ({ ...event, amount: null }));
    const { container } = renderView(staff, "ar", { showAssistant: false });
    const text = container.textContent;
    expect(text).not.toContain("صافي مبيعات اليوم");
    expect(text).not.toContain("مبيعات اليوم بالساعة");
    expect(text).not.toContain("1.28");
    expect(text).not.toContain("176.2");
    expect(text).not.toContain("تسجيل توريد");
    // Who is on the till, sizes, channels by orders, dues by customer.
    expect(text).toContain("الوردية والخزنة");
    expect(text).toContain("محمود عبد الفتاح");
    expect(text).toContain("الكاشير الرئيسي");
    expect(text).toContain("المقاسات اللي بتتحرك");
    expect(text).toContain("الكاشير والقنوات اليوم");
  });

  it("near dues headline is overdue + next 7 on both ledgers, dateless named", () => {
    const dues = structuredClone(BUSY);
    // Supplier total is far bigger than near; customer overdue exists
    // and part is unscheduled. The headline must be 600 + 700 only.
    dues.dues.supplier = {
      total: "2900.00", overdue: "600.00", near_total: "600.00",
      no_due_date_total: "300.00",
      documents: [{ id: "d1", number: "INV-1", supplier_name: "مورد", balance: "600.00", due_date: "2026-12-20", days_overdue: 4 }],
    };
    dues.dues.customer = {
      total_owed: "800.00", overdue_amount: "200.00", due_next_7_days: "500.00",
      near_total: "700.00", unscheduled_amount: "100.00",
      items: [{ customer_id: "c1", customer_name: "عميل", remaining: "200.00", due_date: "2026-12-22", overdue: true }],
    };
    const { container } = renderView(dues);
    const text = container.textContent;
    expect(text).toContain("القريبة = المتأخر + اللي يستحق خلال 7 أيام");
    expect(text).toContain("من عملاء بدون خطة أو ميعاد");
    expect(text).toContain("من العملاء: متأخر + خلال 7 أيام");
  });

  it("renders in English, LTR, with the same figures", () => {
    const { container } = renderView(BUSY, "en");
    expect(container.textContent).toContain("Shop command centre");
    expect(container.textContent).toContain("Today's net sales so far");
    expect(container.textContent).toContain("6% below yesterday");
    expect(container.querySelector('[dir="ltr"]')).toBeTruthy();
  });

  it("all-zero hourly chart is a labelled empty state, not blank, with the now slot on the model axis", () => {
    const quiet = structuredClone(BUSY);
    quiet.today = {
      ...quiet.today,
      gross: "0.00",
      refunded: "0.00",
      net: "0.00",
      orders: 0,
      aov: "0.00",
      delta_pct: null,
      hourly: Array.from({ length: 18 }, (_, hour) => ({
        hour,
        gross: "0.00",
        refunded: "0.00",
        net: "0.00",
        orders: 0,
      })),
      channels: [],
    };
    // as_of 15:20Z is 17:20 in Cairo, so the current hour is 17.
    const { container } = renderView(quiet, "ar", {
      usage: { ...USAGE, totals: { ...USAGE.totals, cost: "0.850784" } },
    });
    const chart = container.querySelector(".hp-chart-wrap svg");
    expect(chart).toBeTruthy();
    expect(chart.textContent).toContain("لا مبيعات مسجلة اليوم بعد.");
    // Grid lines sit at distinct heights instead of collapsing onto the baseline.
    const gridYs = [...chart.querySelectorAll(".hp-chart-grid")].map((line) =>
      Number(line.getAttribute("y1")),
    );
    expect(new Set(gridYs).size).toBe(gridYs.length);
    expect(gridYs.length).toBeGreaterThanOrEqual(3);
    // Every elapsed hour keeps a visible baseline stub.
    expect(chart.querySelectorAll(".hp-chart-bar.is-zero").length).toBe(18);
    // Model axis: chronological left-to-right, current hour last and
    // named on the axis.
    const firstBar = chart.querySelector('rect[data-hour="0"]');
    const nowBar = chart.querySelector('rect[data-hour="17"]');
    expect(nowBar.getAttribute("data-now")).toBe("true");
    expect(Number(nowBar.getAttribute("x"))).toBeGreaterThan(Number(firstBar.getAttribute("x")));
    expect(chart.textContent).toContain("الآن");
    // Assistant cost is rounded to cents on the card.
    expect(container.textContent).toContain("0.85");
    expect(container.textContent).not.toContain("0.850784");
  });

  it("populated chart labels peak and now above their bars (model)", () => {
    const { container } = renderView(BUSY, "ar");
    const chart = container.querySelector(".hp-chart-wrap svg");
    expect(chart.textContent).toContain("الذروة 186 ألف");
    expect(chart.textContent).toContain("الآن 142 ألف");
    expect(container.textContent).toContain("عمود «الآن» لسه بيكمل");
    const now = chart.querySelector('rect[data-hour="17"]');
    const first = chart.querySelector('rect[data-hour="10"]');
    expect(Number(now.getAttribute("x"))).toBeGreaterThan(Number(first.getAttribute("x")));
  });

  it("every homepage i18n key exists in both dictionaries", () => {
    const arKeys = Object.keys(ar).filter((key) => key.startsWith("home.command."));
    const enKeys = Object.keys(en).filter((key) => key.startsWith("home.command."));
    expect(arKeys.sort()).toEqual(enKeys.sort());
    expect(arKeys.length).toBeGreaterThan(100);
    for (const key of [...Object.values(CHANNEL_KEYS), ...Object.values(KIND_KEYS)]) {
      expect(key in ar).toBe(true);
      expect(key in en).toBe(true);
    }
  });
});

describe("homepage container", () => {
  it("fetches /analytics/homepage through apiCached and renders it", async () => {
    apiCachedMock.mockResolvedValue(BUSY);
    accessMock.mockResolvedValue({ permissions: new Set(["billing:read"]) });
    usageMock.mockReturnValue(USAGE);
    render(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <Homepage />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(screen.getByTestId("homepage-skeleton")).toBeTruthy();
    await screen.findByTestId("homepage-command-centre");
    expect(apiCachedMock).toHaveBeenCalledWith("/analytics/homepage", undefined);
  });

  it("shows a retryable error when the read fails", async () => {
    let homepageCalls = 0;
    apiCachedMock.mockImplementation((path) => {
      if (path === "/orders/stages") return Promise.reject(new Error("no orders:read"));
      homepageCalls += 1;
      return homepageCalls === 1 ? Promise.reject(new Error("boom")) : Promise.resolve(BUSY);
    });
    accessMock.mockResolvedValue({ permissions: new Set() });
    usageMock.mockReturnValue(null);
    render(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <Homepage />
        </I18nProvider>
      </MemoryRouter>,
    );
    await screen.findByTestId("homepage-error");
    fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));
    await screen.findByTestId("homepage-command-centre");
    expect(apiCachedMock).toHaveBeenCalledWith("/analytics/homepage", { ttlMs: 0 });
  });
});

describe("homepage content-height geometry (live void guard 2026-12-25)", () => {
  it("cards size to content: no viewport/row stretch, comfortable chart", async () => {
    const { readFileSync } = await import("node:fs");
    const css = readFileSync("src/apparel/dashboard/homepage/homepage.css", "utf8");
    // Stretching rows to fill the viewport made the flat chart a
    // void, the shift card half-empty beside the hero, and empty
    // separator rows filler. None of those rules may return.
    expect(css).toContain(".hp-grid { display: grid; gap: 8px; align-items: start; }");
    expect(css).not.toContain(".hp-grid > .hp-card { height: 100%");
    expect(css).not.toContain("flex: 1.3 1 0");
    expect(css).not.toContain(".hp-card .hp-row { flex: 1 1 auto");
    expect(css).not.toContain(".hp-rows { display: flex; flex-direction: column; margin-top: auto; }");
    expect(css).toContain(".hp-chart-card .hp-chart-wrap svg { width: 100%; height: auto; }");
    expect(css).not.toContain("height: 100px");
    expect(css).toContain("@media (max-height: 1024px)");
    expect(css).toContain("@media (max-height: 900px)");
  });

  it("empty dues/incoming/timeline/sizes collapse to one honest line, no filler rows", () => {
    const quiet = structuredClone(BUSY);
    quiet.dues = {
      supplier: { total: "0.00", overdue: "0.00", near_total: "0.00", no_due_date_total: "0.00", documents: [] },
      customer: { total_owed: "0.00", overdue_amount: "0.00", due_next_7_days: "0.00", near_total: "0.00", unscheduled_amount: "0.00", items: [] },
    };
    quiet.incoming = { total_pieces: 0, orders: [] };
    quiet.sizes = { low: 0, out: 0, rows: [] };
    quiet.timeline = [];
    quiet.today = { ...quiet.today, channels: [], orders: 0, paid_orders: 0 };
    const { container } = renderView(quiet);
    const text = container.textContent;
    for (const line of [
      "لا مستحقات قريبة.",
      "لا توريد قادم مسجل.",
      "لا أحداث مسجلة اليوم بعد.",
      "لا مقاسات تحتاج متابعة الآن.",
      "لا فواتير اليوم بعد.",
    ]) {
      expect(text).toContain(line);
    }
    // The old value-less separator rows are gone.
    for (const filler of ["مستحقات الموردين", "أقساط العملاء", "سجّل توريدًا قادمًا", "استلم وطابق", "بيع ومرتجع", "راجع المقاسات النافدة"]) {
      expect(text).not.toContain(filler);
    }
    // No big zero headline over the dues empty line.
    expect(text).not.toContain("ج.م قريبة");
    expect(container.querySelectorAll(".hp-empty").length).toBe(5);
  });

  it("assistant tokens: total once when input equals total, breakdown only when distinct", () => {
    const { container } = renderView(BUSY, "ar", {
      usage: { days: 24, totals: { cost: "0.85", tokens_in: 1334, tokens_out: 0 }, error: "", retry: vi.fn() },
    });
    expect(container.textContent.split("1,334").length - 1).toBe(1);
    expect(container.textContent).toContain("الرموز المستهلكة");
    expect(container.textContent).not.toContain("رموز الإدخال");
    cleanup();
    const distinct = renderView(BUSY, "ar", {
      usage: { days: 24, totals: { cost: "212.00", tokens_in: 900000, tokens_out: 300000 }, error: "", retry: vi.fn() },
    });
    expect(distinct.container.textContent).toContain("1,200,000");
    expect(distinct.container.textContent).toContain("900,000");
    expect(distinct.container.textContent).toContain("300,000");
  });

  it("all-zero chart takes comfortable space with a denser hour axis", () => {
    const quiet = structuredClone(BUSY);
    quiet.today = {
      ...quiet.today,
      hourly: Array.from({ length: 24 }, (_, hour) => ({
        hour,
        gross: "0.00",
        refunded: "0.00",
        net: "0.00",
        orders: 0,
      })),
    };
    const { container } = renderView(quiet);
    const wrap = container.querySelector(".hp-chart-wrap.is-empty");
    expect(wrap).toBeTruthy();
    // Comfortable plot geometry, full width via aspect ratio —
    // never the flat 64px strip HAMED rejected live.
    expect(wrap.querySelector("svg").getAttribute("viewBox")).toBe("0 0 1280 190");
    const axisLabels = [...wrap.querySelectorAll(".hp-chart-axis")].map((node) => node.textContent);
    // Hours up to now only (17:20 Cairo => 0..17, labelled every second
    // hour) plus the zero grid label and the named now slot — future
    // hours are never drawn.
    expect(axisLabels.length).toBeGreaterThanOrEqual(10);
    expect(wrap.textContent).toContain("الآن");
  });

  it("each card drawer has its own shape, not one generic profile", async () => {
    renderView();
    const cases = [
      [/صافي مبيعات اليوم/, ".hp-d-net-hero"],
      [/الوردية والخزنة/, ".hp-d-session"],
      [/مبيعات اليوم بالساعة/, ".hp-d-hours"],
      [/المقاسات اللي بتتحرك/, ".hp-d-stock"],
      [/المستحقات القريبة/, ".hp-d-dues section"],
      [/الوارد القادم/, ".hp-d-progress"],
      [/الكاشير والقنوات اليوم/, ".hp-d-channel"],
      [/خط اليوم/, ".hp-d-timeline li"],
    ];
    for (const [name, selector] of cases) {
      fireEvent.click(screen.getAllByRole("button", { name })[0]);
      const dialog = await screen.findByRole("dialog");
      expect(dialog.querySelector(selector), String(name)).toBeTruthy();
      expect(dialog.querySelector(".hp-facts")).toBeNull();
      fireEvent.keyDown(dialog, { key: "Escape" });
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
  });
});

describe("product majors: orders work + no future chart hours", () => {
  it("shows open order work linking to its stage, and COD with couriers", () => {
    renderView(BUSY, "ar", {
      ordersWork: {
        stages: { confirm: 3, pick: 2, ship: 0, cod: 4, problem: 1, all: 40 },
        cod_awaiting_settlement_by_currency: { EGP: "4500.00" },
      },
    });
    const strip = screen.getByTestId("homepage-orders-work");
    expect(strip.textContent).toContain("3 بانتظار التأكيد");
    expect(strip.textContent).toContain("1 مشكلة محتاجة حل");
    expect(strip.textContent).toContain("مع المناديب");
    expect(strip.querySelector('a[href="/orders?stage=confirm"]')).toBeTruthy();
    expect(strip.querySelector('a[href="/orders?stage=problem"]')).toBeTruthy();
    expect(strip.querySelector('a[href="/orders?stage=ship"]')).toBeFalsy();
  });

  it("no work, no strip (never zero filler)", () => {
    renderView(BUSY, "ar", {
      ordersWork: { stages: { confirm: 0, pick: 0, ship: 0, cod: 0, problem: 0, all: 0 }, cod_awaiting_settlement_by_currency: {} },
    });
    expect(screen.queryByTestId("homepage-orders-work")).toBeNull();
  });

  it("chart never draws hours after now, even if the payload carries them", () => {
    const data = structuredClone(BUSY);
    data.today.hourly = Array.from({ length: 24 }, (_, hour) => ({
      hour, gross: "100.00", refunded: "0.00", net: "100.00", orders: 1,
    }));
    const { container } = renderView(data);
    // as_of 15:20Z = 17:20 Cairo: hours 0..17 only.
    expect(container.querySelectorAll(".hp-chart-bar")).toHaveLength(18);
  });
});

describe("domain payload consumption", () => {
  it("hero counts paid invoices; sizes show coverage/returns; broken promise surfaces", () => {
    const data = structuredClone(BUSY);
    data.today.paid_orders = 900;
    data.sizes.rows[0].returned_7d = 5;
    data.sizes.rows[0].coverage_days = 0;
    data.sizes.rows[1].coverage_days = 4.5;
    data.incoming.overdue_promise_orders = 2;
    data.incoming.overdue_promise_pieces = 140;
    const { container } = renderView(data);
    expect(container.textContent).toContain("900 فاتورة مدفوعة");
    expect(container.textContent).toContain("رجع منه 5 في 7 أيام");
    expect(container.textContent).toContain("يكفي 4.5 يوم");
    expect(screen.getByTestId("homepage-incoming-broken-promise").textContent).toContain("140");
  });

  it("channels card falls back to the order count, never contradicts the hero", () => {
    const data = structuredClone(BUSY);
    data.today.channels = [];
    const { container } = renderView(data);
    expect(container.textContent).toContain("تفصيل قنواتها لسه ما وصلش");
  });
});
