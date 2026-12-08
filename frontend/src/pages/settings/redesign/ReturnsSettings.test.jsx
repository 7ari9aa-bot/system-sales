// @vitest-environment jsdom
/**
 * ReturnsSettings, failing-first.
 *
 * - Return/exchange windows, restock default, cash-only refund, return
 *   reasons -> POST /settings/bulk (real keys, enforced at the till).
 * - Return/exchange policy texts -> PUT /ai/store-policies/{return,exchange}.
 * - Discounts are REAL rules: list from GET /pricing/discount-rules, add via
 *   POST (kind percent, scope order), stop via POST .../status {archived}.
 *   There is no delete endpoint, so the list offers archive, not delete.
 * - No loyalty controls: no loyalty backend exists. No return-approval-amount
 *   control: no such key exists. Neither is rendered.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));

import ReturnsSettings from "./ReturnsSettings";

const EFFECTIVE = {
  "pos.return_max_days": { value: 14 },
  "pos.exchange_max_days": { value: 0 },
  "pos.return_restock_default": { value: true },
  "pos.refund_cash_only": { value: false },
  "pos.return_reasons": { value: ["المقاس غير مناسب", "لون مختلف"] },
  "pricing.max_order_discount_pct": { value: 50 },
  "pricing.stacked_discounts": { value: false },
  "pricing.auto_apply_offers": { value: true },
};

const RULES = [
  {
    id: "r1",
    name: "خصم الفساتين",
    code: null,
    kind: "percent",
    value: "10.00",
    scope: "order",
    target_id: null,
    min_subtotal: null,
    max_discount: null,
    requires_code: false,
    priority: 0,
    status: "active",
    starts_on: null,
    ends_on: null,
  },
];

function setupApi() {
  apiMock.mockImplementation(async (path, opts) => {
    if (path.startsWith("/settings/effective")) return EFFECTIVE;
    if (path === "/pricing/discount-rules" && !opts?.method) return RULES;
    if (path === "/ai/store-policies") {
      return {
        max_chars: 1500,
        items: [
          { key: "return", title: "سياسة المرتجع", content: "المرتجع خلال 14 يوماً.", published: true },
          { key: "exchange", title: "سياسة التبديل", content: "التبديل خلال 14 يوماً.", published: true },
        ],
      };
    }
    if (opts?.method === "POST" && path === "/pricing/discount-rules") {
      return { ...RULES[0], id: "r2", name: "خصم جديد", value: "20.00" };
    }
    if (opts?.method === "POST" || opts?.method === "PUT") return {};
    return {};
  });
}

afterEach(() => {
  cleanup();
  apiMock.mockClear();
});

function renderPage() {
  return render(
    <I18nProvider forceLang="ar">
      <MemoryRouter>
        <ReturnsSettings />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("ReturnsSettings", () => {
  it("the return window stepper writes pos.return_max_days", async () => {
    setupApi();
    renderPage();
    fireEvent.click(await screen.findByLabelText("زيادة المرتجع خلال كم يوم؟"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({ settings: { "pos.return_max_days": 15 } }),
        }),
      ),
    );
  });

  it("the exchange window explains that 0 means the same as returns", async () => {
    setupApi();
    renderPage();
    expect(
      await screen.findByText("0 يعني نفس مهلة المرتجع."),
    ).toBeTruthy();
  });

  it("adding a return reason appends it to the stored list", async () => {
    setupApi();
    renderPage();
    fireEvent.change(await screen.findByPlaceholderText("سبب جديد — مثلاً: خامة غير مناسبة"), {
      target: { value: "خامة غير مناسبة" },
    });
    fireEvent.click(screen.getByText("إضافة سبب"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({
            settings: {
              "pos.return_reasons": ["المقاس غير مناسب", "لون مختلف", "خامة غير مناسبة"],
            },
          }),
        }),
      ),
    );
  });

  it("lists real discount rules and adds one as a percent rule", async () => {
    setupApi();
    renderPage();
    expect(await screen.findByText("خصم الفساتين")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("اسم الخصم — مثلاً: خصم العيد"), {
      target: { value: "خصم العيد" },
    });
    fireEvent.change(screen.getByLabelText("نسبة الخصم %"), { target: { value: "20" } });
    fireEvent.click(screen.getByText("إضافة خصم"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/pricing/discount-rules",
        expect.objectContaining({
          method: "POST",
          body: expect.objectContaining({ name: "خصم العيد", kind: "percent", value: "20", scope: "order" }),
        }),
      ),
    );
  });

  it("stopping a discount archives it — there is no delete endpoint", async () => {
    setupApi();
    renderPage();
    fireEvent.click(await screen.findByLabelText("إيقاف خصم الفساتين"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/pricing/discount-rules/r1/status", {
        method: "POST",
        body: { status: "archived" },
      }),
    );
    expect(screen.queryByLabelText("حذف خصم الفساتين")).toBeNull();
  });

  it("the return policy text saves to the policies endpoint", async () => {
    setupApi();
    renderPage();
    const text = await screen.findByLabelText("ماذا نقول للعميل عن المرتجع؟");
    fireEvent.change(text, { target: { value: "المرتجع خلال 30 يوماً." } });
    fireEvent.click(screen.getByText("حفظ سياسة المرتجع"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/ai/store-policies/return", {
        method: "PUT",
        body: { content: "المرتجع خلال 30 يوماً." },
      }),
    );
  });

  it("renders no loyalty controls — there is no loyalty backend", async () => {
    setupApi();
    renderPage();
    await screen.findByText("خصم الفساتين");
    // The honest one-line note may say loyalty does not exist yet, but no
    // loyalty toggle, stepper or input is rendered.
    expect(screen.queryByText("تفعيل نقاط الولاء")).toBeNull();
    expect(screen.queryByLabelText(/يعطي نقطة/)).toBeNull();
    expect(screen.queryByText("سجّل العميل في الولاء تلقائياً عند أول شراء")).toBeNull();
  });
});

describe("ReturnsSettings owner-facing Arabic (settings-quality slice C)", () => {
  it("built-in return reason codes read in Arabic, never raw English", async () => {
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) {
        return {
          ...EFFECTIVE,
          "pos.return_reasons": { value: ["size", "defect", "changed_mind", "wrong_item", "لون مختلف"] },
        };
      }
      if (path === "/pricing/discount-rules" && !opts?.method) return RULES;
      if (path === "/ai/store-policies") return { items: [] };
      return {};
    });
    const { container } = renderPage();
    expect(await screen.findByText("المقاس")).toBeTruthy();
    expect(screen.getByText("عيب في القطعة")).toBeTruthy();
    expect(screen.getByText("غيّر العميل رأيه")).toBeTruthy();
    expect(screen.getByText("قطعة خطأ")).toBeTruthy();
    expect(screen.getByText("لون مختلف")).toBeTruthy();
    for (const code of ["size", "defect", "changed_mind", "wrong_item"]) {
      expect(container.textContent).not.toContain(code);
    }
    expect(screen.getByLabelText("حذف سبب المقاس")).toBeTruthy();
  });

  it("discount percent is bidi-isolated and the end date reads in Arabic", async () => {
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) return EFFECTIVE;
      if (path === "/pricing/discount-rules" && !opts?.method) {
        return [{ ...RULES[0], value: "5.00", ends_on: "2026-12-31" }];
      }
      if (path === "/ai/store-policies") return { items: [] };
      return {};
    });
    const { container } = renderPage();
    await screen.findByText("خصم الفساتين");
    // ⁦5%⁩ as one isolated token: reads «خصم 5%», never «خصم %5».
    expect(container.textContent).toContain("خصم ⁦5%⁩");
    expect(container.textContent).toContain("حتى 31 ديسمبر 2026");
    expect(container.textContent).not.toContain("2026-12-31");
  });

  it("the status message follows the discount: stopping it clears the «شغال» claim", async () => {
    let rules = [];
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) return EFFECTIVE;
      if (path === "/pricing/discount-rules" && !opts?.method) return rules;
      if (path === "/pricing/discount-rules" && opts?.method === "POST") {
        rules = [{ ...RULES[0], id: "r9", name: "خصم اختبار", value: "5.00" }];
        return rules[0];
      }
      if (path === "/pricing/discount-rules/r9/status") {
        rules = [{ ...rules[0], status: "archived" }];
        return {};
      }
      if (path === "/ai/store-policies") return { items: [] };
      return {};
    });
    const { container } = renderPage();
    fireEvent.change(await screen.findByPlaceholderText("اسم الخصم — مثلاً: خصم العيد"), {
      target: { value: "خصم اختبار" },
    });
    fireEvent.change(screen.getByLabelText("نسبة الخصم %"), { target: { value: "5" } });
    fireEvent.click(screen.getByText("إضافة خصم"));
    expect(await screen.findByText(/بقى شغال عند الكاشير/)).toBeTruthy();

    fireEvent.click(await screen.findByLabelText("إيقاف خصم اختبار"));
    expect(await screen.findByText(/اتوقف/)).toBeTruthy();
    expect(container.textContent).not.toContain("بقى شغال عند الكاشير فوراً");
  });

  it("loyalty is an honest coming-soon section with no fake controls", async () => {
    setupApi();
    const { container } = renderPage();
    await screen.findByText("خصم الفساتين");
    expect(screen.getAllByText("نقاط الولاء").length).toBeGreaterThan(0);
    expect(screen.getByText("قريباً")).toBeTruthy();
    expect(container.textContent).not.toContain("لسه مش موجودة في النظام");
    const loyalty = container.querySelector("#loyalty");
    expect(loyalty).toBeTruthy();
    expect(loyalty.querySelectorAll("button, input, select, textarea").length).toBe(0);
  });

  it("picking an end date echoes it back in Arabic beside the field", async () => {
    setupApi();
    const { container } = renderPage();
    await screen.findByText("خصم الفساتين");
    fireEvent.change(screen.getByLabelText("تاريخ انتهاء الخصم"), {
      target: { value: "2026-12-31" },
    });
    expect(container.textContent).toContain("ينتهي 31 ديسمبر 2026");
  });
});

describe("ReturnsSettings v2 pricing policy + deposit (audit)", () => {
  it("pricing policy keys save; deposit policy has a home", async () => {
    setupApi();
    renderPage();
    fireEvent.click((await screen.findAllByRole("button", { name: /سياسة الأسعار/ })).at(-1));
    fireEvent.click(screen.getByLabelText("السماح بالبيع تحت التكلفة"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "pricing.allow_price_below_cost": true } }) })));
    fireEvent.change(screen.getByLabelText("تقريب السعر"), { target: { value: "0.5" } });
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "pricing.round_prices_to": "0.5" } }) })));
    expect(screen.getAllByRole("button", { name: /العربون/ }).length).toBeGreaterThan(0);
  });
});
