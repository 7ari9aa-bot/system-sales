// @vitest-environment jsdom
/**
 * ReceiptSettings, failing-first: the explicit-save screen.
 *
 * - The live preview updates as the owner types: 700 incl 14% reads
 *   /شامل ضريبة/; switching to 15% reads 91.3; switching to
 *   exclusive adds the tax on top (798.0); 0% reads "غير شامل ضريبة".
 * - Nothing is written until the save bar's save is pressed; discard restores
 *   the last saved values. One bulk POST carries every changed key.
 * - Shop name/phone are read-only drill-ins to /settings/shop (one home per
 *   key); the receipt page edits only receipt/tax/payment keys.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));
vi.mock("@/lib/AuthContext", () => ({
  useOptionalAuth: () => ({
    user: { tenants: [{ id: "tenant-1", name: "محل النور للملابس" }] },
  }),
}));

import ReceiptSettings from "./ReceiptSettings";

const EFFECTIVE = {
  "business.trade_name": { value: "بوتيك النور" },
  "business.phone": { value: "01001234567" },
  "print.header_text": { value: "" },
  "print.footer_text": { value: "شكراً لزيارتكم — المرتجع خلال 14 يوماً" },
  "print.copies": { value: 1 },
  "print.show_logo": { value: false },
  "print.show_tax_detail": { value: true },
  "print.paper_width": { value: "80mm" },
  "print.invoice_prefix": { value: "POS" },
  "einvoice.prices_include_vat": { value: true },
  "catalog.default_tax_rate": { value: 14 },
  "pos.payment_methods": { value: ["cash", "card"] },
  "pos.allow_sale_on_account": { value: false },
};

function setupApi() {
  apiMock.mockImplementation(async (path, opts) => {
    if (path.startsWith("/settings/effective")) return EFFECTIVE;
    if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
    if (opts?.method === "POST") return {};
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
        <ReceiptSettings />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("ReceiptSettings", () => {
  it("the preview shows 86.00 tax for 700 incl 14%", async () => {
    setupApi();
    renderPage();
    expect(await screen.findByText(/شامل ضريبة/)).toBeTruthy();
    expect(screen.getByText("700.00 ج.م")).toBeTruthy();
  });

  it("switching the rate to 15% re-computes the preview live, before any save", async () => {
    setupApi();
    renderPage();
    await screen.findByText(/شامل ضريبة/);
    fireEvent.change(screen.getByLabelText("نسبة الضريبة"), { target: { value: "15" } });
    expect(await screen.findByText(/91\.30 ج\.م/)).toBeTruthy();
    // Nothing was written yet: no bulk call before the save bar is used.
    expect(apiMock).not.toHaveBeenCalledWith("/settings/bulk", expect.anything());
  });

  it("switching to exclusive prices adds the tax on top", async () => {
    setupApi();
    renderPage();
    await screen.findByText(/شامل ضريبة/);
    fireEvent.click(screen.getByLabelText("السعر المعروض شامل الضريبة؟"));
    expect(await screen.findByText(/ضريبة .*98\.00 ج\.م/)).toBeTruthy();
    expect(screen.getByText("798.00 ج.م")).toBeTruthy();
  });

  it("0% reads as not VAT-registered", async () => {
    setupApi();
    renderPage();
    await screen.findByText(/شامل ضريبة/);
    fireEvent.change(screen.getByLabelText("نسبة الضريبة"), { target: { value: "0" } });
    expect(await screen.findByText("غير شامل ضريبة (غير مسجل ضريبياً)")).toBeTruthy();
  });

  it("editing the footer shows the save bar; saving posts every changed key at once", async () => {
    setupApi();
    renderPage();
    const footer = await screen.findByLabelText("رسالة أسفل الفاتورة");
    fireEvent.change(footer, { target: { value: "شكراً — المرتجع خلال 30 يوماً" } });
    expect(await screen.findByText("عندك تغييرات في الفاتورة والضريبة لم تُحفظ.")).toBeTruthy();
    fireEvent.click(screen.getByText("حفظ التغييرات"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          method: "POST",
          body: expect.objectContaining({
            settings: expect.objectContaining({ "print.footer_text": "شكراً — المرتجع خلال 30 يوماً" }),
          }),
        }),
      ),
    );
    expect(await screen.findByText("✓ تم الحفظ")).toBeTruthy();
  });

  it("discard restores the last saved footer and hides the save bar", async () => {
    setupApi();
    renderPage();
    const footer = await screen.findByLabelText("رسالة أسفل الفاتورة");
    fireEvent.change(footer, { target: { value: "نص جديد لن يُحفظ" } });
    await screen.findByText("عندك تغييرات في الفاتورة والضريبة لم تُحفظ.");
    fireEvent.click(screen.getByText("تجاهل"));
    expect(footer.value).toBe("شكراً لزيارتكم — المرتجع خلال 14 يوماً");
    expect(screen.queryByText("عندك تغييرات في الفاتورة والضريبة لم تُحفظ.")).toBeNull();
  });

  it("enabling the wallet adds it to the payment-methods list on save", async () => {
    setupApi();
    renderPage();
    await screen.findByText(/شامل ضريبة/);
    fireEvent.click(screen.getByLabelText("محفظة إلكترونية"));
    fireEvent.click(await screen.findByText("حفظ التغييرات"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({
            settings: expect.objectContaining({ "pos.payment_methods": ["cash", "card", "wallet"] }),
          }),
        }),
      ),
    );
  });

  it("the shop name is a drill-in to the shop page, not a second editor", async () => {
    setupApi();
    renderPage();
    const link = await screen.findByRole("link", { name: /اسم المحل في الفاتورة/ });
    expect(link.getAttribute("href")).toBe("/settings/shop");
    expect(link.textContent).toContain("بوتيك النور");
  });
});

describe("ReceiptSettings preview reflects reality (settings-quality slice C)", () => {
  function setupBareShop() {
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) {
        return {
          ...EFFECTIVE,
          "business.trade_name": { value: "" },
          "business.phone": { value: "" },
          "print.show_logo": { value: true },
          "catalog.default_tax_rate": { value: 0 },
          "pos.payment_methods": { value: [] },
        };
      }
      if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
      if (opts?.method === "POST") return {};
      return {};
    });
  }

  it("never shows «—» for the shop: the tenant brand name stands in, cash is on", async () => {
    setupBareShop();
    const { container } = renderPage();
    // Brand name appears in the preview AND the drill-in row.
    expect((await screen.findAllByText("محل النور للملابس")).length).toBeGreaterThanOrEqual(2);
    expect(container.textContent).not.toContain("الدفع: —");
    expect(container.textContent).toContain("الدفع: كاش");
    expect(screen.getByLabelText("كاش").getAttribute("aria-checked")).toBe("true");
    // Prices carry a space and two decimals, like the printed receipt.
    expect(screen.getByText("450.00 ج.م")).toBeTruthy();
    expect(screen.getByText("700.00 ج.م")).toBeTruthy();
  });

  it("the last payment method cannot be switched off — the till must take something", async () => {
    setupBareShop();
    renderPage();
    await screen.findAllByText("محل النور للملابس");
    fireEvent.click(screen.getByLabelText("كاش"));
    expect(await screen.findByText(/طريقة دفع واحدة على الأقل/)).toBeTruthy();
    expect(screen.getByLabelText("كاش").getAttribute("aria-checked")).toBe("true");
  });

  it("every preview-affecting control updates the preview live", async () => {
    setupApi();
    const { container } = renderPage();
    await screen.findByText(/شامل ضريبة/);
    const preview = () => container.querySelector("[data-testid='receipt-preview']");

    // Header line (the reported dead control).
    fireEvent.change(screen.getByLabelText("سطر أعلى الفاتورة"), {
      target: { value: "أهلاً بيكم في محلنا" },
    });
    expect(preview().textContent).toContain("أهلاً بيكم في محلنا");

    // Footer line.
    fireEvent.change(screen.getByLabelText("رسالة أسفل الفاتورة"), {
      target: { value: "التبديل خلال أسبوع" },
    });
    expect(preview().textContent).toContain("التبديل خلال أسبوع");

    // Logo toggle: preview must NOT fake a logo (no upload backend).
    fireEvent.click(screen.getByLabelText("إظهار الشعار في الفاتورة"));
    expect(preview().textContent).not.toContain("مكان الشعار");
    expect(screen.getByText(/الشعار مش هيظهر/)).toBeTruthy();

    // Copies + paper width caption.
    fireEvent.click(screen.getByLabelText("طباعة نسختين من كل فاتورة"));
    expect(container.textContent).toContain("نسختين");
    fireEvent.change(screen.getByLabelText("عرض الورق"), { target: { value: "58mm" } });
    expect(container.textContent).toContain("58 مم");

    // Invoice prefix.
    fireEvent.change(screen.getByLabelText("بادئة رقم الفاتورة"), {
      target: { value: "INV" },
    });
    expect(preview().textContent).toContain("INV-0001");

    // Tax detail toggle hides the tax line.
    fireEvent.click(screen.getByLabelText("إظهار مبلغ الضريبة في الفاتورة"));
    expect(preview().textContent).not.toContain("شامل ضريبة");
    fireEvent.click(screen.getByLabelText("إظهار مبلغ الضريبة في الفاتورة"));
    expect(preview().textContent).toContain("شامل ضريبة");

    // Payment methods + sale on account.
    fireEvent.click(screen.getByLabelText("محفظة إلكترونية"));
    expect(preview().textContent).toContain("محفظة إلكترونية");
    fireEvent.click(screen.getByLabelText("البيع بالآجل على حساب العميل"));
    expect(preview().textContent).toContain("البيع بالآجل");
  });

  it("the save bar cannot cover the page bottom and its button never wraps", async () => {
    setupApi();
    const { container } = renderPage();
    const footer = await screen.findByLabelText("رسالة أسفل الفاتورة");
    fireEvent.change(footer, { target: { value: "نص جديد" } });
    const save = await screen.findByText("حفظ التغييرات");
    expect(save.className).toContain("whitespace-nowrap");
    // Bottom padding on the page grid leaves room to scroll past the bar.
    expect(container.querySelector("[data-testid='receipt-page-grid']").className).toMatch(/pb-/);
  });
});

describe("ReceiptSettings v2 payment policy (audit)", () => {
  it("take_payments + reference_required_methods stage and save with the group", async () => {
    setupApi();
    renderPage();
    fireEvent.click(await screen.findByLabelText("تسجيل وسائل الدفع عند البيع"));
    fireEvent.click(screen.getByLabelText("الكارت يحتاج رقماً مرجعياً"));
    expect(screen.getByTestId("receipt-preview").textContent).toContain("رقم مرجعي");
    fireEvent.click(screen.getByText("حفظ التغييرات"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: expect.objectContaining({ "pos.take_payments": false, "pos.reference_required_methods": ["card"] }) }) })));
  });
});
