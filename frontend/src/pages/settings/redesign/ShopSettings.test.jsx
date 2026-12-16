// @vitest-environment jsdom
/**
 * ShopSettings, failing-first: every control on the shop screen must persist
 * through an endpoint that already exists.
 *
 * - Store name/phone/address/city/postal/email/website -> POST /settings/bulk
 * - Currency -> PUT /tenants/{id}/currency (+ timezone, derived from country)
 * - Hours policy text -> PUT /ai/store-policies/hours
 * - Branches list -> GET /hierarchy/workspaces + locations; add branch ->
 *   POST /hierarchy/workspaces/{id}/locations (name + code; Location has no
 *   phone field, so the form does not ask for one)
 * - Multi-branch toggle -> POST /settings/bulk organization.multi_branch
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { tenants: [{ id: "tenant-1", name: "بوتيك النور", slug: "nour", role_code: "owner" }] },
    refreshUser: vi.fn(async () => ({})),
  }),
}));

import ShopSettings from "./ShopSettings";

const EFFECTIVE = {
  "business.trade_name": { value: "بوتيك النور" },
  "business.phone": { value: "01001234567" },
  "business.email": { value: "hello@nour.example" },
  "business.website": { value: "https://nour.example" },
  "business.address.line1": { value: "12 شارع عباس العقاد" },
  "business.address.city": { value: "القاهرة" },
  "business.address.postal_code": { value: "11371" },
  "organization.multi_branch": { value: true },
};

function setupApi() {
  apiMock.mockImplementation(async (path, opts) => {
    if (path.startsWith("/settings/effective")) return EFFECTIVE;
    if (path === "/hierarchy/workspaces") return { items: [{ id: "w1", name: "بوتيك النور" }] };
    if (path === "/hierarchy/workspaces/w1/locations") {
      return { items: [{ id: "b1", name: "الفرع الرئيسي", code: "MAIN", is_active: true, hours: null }] };
    }
    if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
    if (path === "/tenants/tenant-1/timezone") return { timezone: "Africa/Cairo" };
    if (path === "/ai/store-policies") {
      return { max_chars: 1500, items: [{ key: "hours", title: "ساعات العمل", content: "من 9 الصبح لحد 10 بالليل", published: true }] };
    }
    if (opts?.method === "POST" || opts?.method === "PUT" || opts?.method === "PATCH") return {};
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
        <ShopSettings />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("ShopSettings", () => {
  it("shows the stored shop name and saves a rename through bulk", async () => {
    setupApi();
    renderPage();
    const name = await screen.findByLabelText("اسم المحل");
    expect(name.value).toBe("بوتيك النور");
    fireEvent.change(name, { target: { value: "بوتيك النور الجديد" } });
    fireEvent.blur(name);
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          method: "POST",
          body: expect.objectContaining({ settings: { "business.trade_name": "بوتيك النور الجديد" } }),
        }),
      ),
    );
    expect(await screen.findByText("✓ تم الحفظ")).toBeTruthy();
  });

  it("seeds the shop name from the brand when the setting is unset (legacy shops)", async () => {
    setupApi();
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) {
        return { ...EFFECTIVE, "business.trade_name": { value: "" } };
      }
      if (path === "/hierarchy/workspaces") return { items: [{ id: "w1", name: "بوتيك النور" }] };
      if (path === "/hierarchy/workspaces/w1/locations") return { items: [] };
      if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
      if (path === "/tenants/tenant-1/timezone") return { timezone: "Africa/Cairo" };
      if (path === "/ai/store-policies") return { max_chars: 1500, items: [] };
      if (opts?.method === "POST" || opts?.method === "PUT" || opts?.method === "PATCH") return {};
      return {};
    });
    renderPage();
    const name = await screen.findByLabelText("اسم المحل");
    // Hydration fills the field from the tenant (brand) name and persists
    // it once — the owner never sees an empty name for a named shop.
    await waitFor(() => expect(name.value).toBe("بوتيك النور"));
    expect(apiMock).toHaveBeenCalledWith(
      "/settings/bulk",
      expect.objectContaining({
        method: "POST",
        body: expect.objectContaining({ settings: { "business.trade_name": "بوتيك النور" } }),
      }),
    );
  });

  it("saves the phone the same way", async () => {
    setupApi();
    renderPage();
    const phone = await screen.findByLabelText("رقم هاتف المحل");
    fireEvent.change(phone, { target: { value: "01112223333" } });
    fireEvent.blur(phone);
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({ settings: { "business.phone": "01112223333" } }),
        }),
      ),
    );
  });

  it("changing the currency writes currency and its timezone together", async () => {
    setupApi();
    renderPage();
    const currency = await screen.findByLabelText("العملة: جنيه مصري / ريال سعودي");
    expect(currency.value).toBe("EGP");
    // Currency change relabels (never converts) prices, so it confirms first.
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.change(currency, { target: { value: "SAR" } });
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("لن تتحول"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/currency", {
        method: "PUT",
        body: { currency: "SAR" },
      }),
    );
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/timezone", {
        method: "PUT",
        body: { timezone: "Asia/Riyadh" },
      }),
    );
  });

  it("lists branches and adds one by name and code", async () => {
    setupApi();
    renderPage();
    expect(await screen.findByText("الفرع الرئيسي")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("اسم الفرع الجديد — مثلاً: فرع المعادي"), {
      target: { value: "فرع المعادي" },
    });
    fireEvent.click(screen.getByText("إضافة فرع"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/hierarchy/workspaces/w1/locations", {
        method: "POST",
        body: { name: "فرع المعادي", code: null },
      }),
    );
  });

  it("does not ask for a branch phone — Location has no phone field", async () => {
    setupApi();
    renderPage();
    await screen.findByText("الفرع الرئيسي");
    expect(screen.queryByPlaceholderText(/هاتف الفرع/)).toBeNull();
  });

  it("legacy free-text hours migrate into the structured editor and save as text", async () => {
    setupApi();
    renderPage();
    const open = await screen.findByLabelText("السبت — وقت الفتح");
    expect(open.value).toBe("09:00");
    expect(screen.getByLabelText("السبت — وقت الإغلاق").value).toBe("22:00");
    fireEvent.change(open, { target: { value: "10:00" } });
    fireEvent.click(screen.getByText("حفظ ساعات العمل"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/ai/store-policies/hours", {
        method: "PUT",
        body: { content: expect.stringContaining("السبت: من 10 صباحاً إلى 10 مساءً") },
      }),
    );
  });

  it("an open day without times is refused by name, never silently dropped", async () => {
    setupApi();
    renderPage();
    const open = await screen.findByLabelText("السبت — وقت الفتح");
    fireEvent.change(open, { target: { value: "" } });
    fireEvent.click(screen.getByText("حفظ ساعات العمل"));
    expect(await screen.findByText(/يوم السبت مفتوح من غير مواعيد/)).toBeTruthy();
    expect(apiMock).not.toHaveBeenCalledWith(
      "/ai/store-policies/hours",
      expect.objectContaining({ method: "PUT" }),
    );
  });

  it("empty profile hydrates the shop name from the tenant and warns what is missing", async () => {
    apiMock.mockImplementation(async (path, opts) => {
      if (path.startsWith("/settings/effective")) return { "organization.multi_branch": { value: false } };
      if (path === "/hierarchy/workspaces") return { items: [] };
      if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
      if (path === "/tenants/tenant-1/timezone") return { timezone: "Africa/Cairo" };
      if (path === "/ai/store-policies") return { max_chars: 1500, items: [] };
      if (opts?.method) return {};
      return {};
    });
    renderPage();
    expect(await screen.findByText(/بيانات محلك ما تزال ناقصة/)).toBeTruthy();
    expect(screen.getAllByText(/رقم هاتف المحل/).length).toBeGreaterThan(1);
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/bulk",
        expect.objectContaining({
          body: expect.objectContaining({ settings: { "business.trade_name": "بوتيك النور" } }),
        }),
      ),
    );
  });

  it("a failed save says so loudly instead of pretending", async () => {
    setupApi();
    // Fail the bulk save only; every load still answers.
    apiMock.mockImplementation(async (path, _opts) => {
      if (path.startsWith("/settings/effective")) return EFFECTIVE;
      if (path === "/hierarchy/workspaces") return { items: [] };
      if (path === "/tenants/tenant-1/currency") return { currency: "EGP" };
      if (path === "/tenants/tenant-1/timezone") return { timezone: "Africa/Cairo" };
      if (path === "/ai/store-policies") return { max_chars: 1500, items: [] };
      if (path === "/settings/bulk") throw new Error("تعذّر الحفظ — حاول مرة أخرى.");
      return {};
    });
    renderPage();
    const name = await screen.findByLabelText("اسم المحل");
    fireEvent.change(name, { target: { value: "اسم جديد" } });
    fireEvent.blur(name);
    expect(await screen.findByText("تعذّر الحفظ — حاول مرة أخرى.")).toBeTruthy();
  });
});

describe("ShopSettings save errors never show the raw provider message", () => {
  it("a failed hours save shows plain Arabic, not the embedding provider 404", async () => {
    setupApi();
    const base = apiMock.getMockImplementation();
    apiMock.mockImplementation(async (path, opts) => {
      if (path === "/ai/store-policies/hours" && opts?.method === "PUT") {
        throw new Error("embedding failed with HTTP 404");
      }
      return base(path, opts);
    });
    renderPage();
    const open = await screen.findByLabelText("السبت — وقت الفتح");
    fireEvent.change(open, { target: { value: "10:00" } });
    fireEvent.click(screen.getByText("حفظ ساعات العمل"));
    expect(await screen.findByText("تعذّر حفظ ساعات العمل — حاول مرة أخرى.")).toBeTruthy();
    expect(screen.queryByText(/embedding failed/)).toBeNull();
  });

  it("a failed policy save shows plain Arabic, not the raw API message", async () => {
    setupApi();
    const base = apiMock.getMockImplementation();
    apiMock.mockImplementation(async (path, opts) => {
      if (path === "/ai/store-policies/warranty" && opts?.method === "PUT") {
        throw new Error("embedding failed with HTTP 404");
      }
      return base(path, opts);
    });
    renderPage();
    await screen.findByLabelText("اسم المحل");
    fireEvent.click(screen.getAllByRole("button", { name: /سياسات المحل/ }).at(-1));
    const warranty = await screen.findByLabelText("ماذا نقول عن الضمان؟");
    fireEvent.change(warranty, { target: { value: "الضمان 30 يوم" } });
    fireEvent.click(screen.getByText("حفظ سياسة الضمان"));
    expect(await screen.findByText("تعذّر الحفظ — حاول مرة أخرى.")).toBeTruthy();
    expect(screen.queryByText(/embedding failed/)).toBeNull();
  });
});

describe("ShopSettings v2 completeness (audit)", () => {
  it("tenant rename is distinct from trade_name; no dead brand-colour control", async () => {
    setupApi();
    renderPage();
    const brand = await screen.findByLabelText("اسم النشاط في النظام");
    fireEvent.change(brand, { target: { value: "نور جروب" } });
    fireEvent.blur(brand);
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/tenants/tenant-1/name", { method: "PUT", body: { name: "نور جروب" } }));
    // organization.brand_color has no reader — the control is gone.
    expect(screen.queryByLabelText("لون العلامة التجارية")).toBeNull();
  });

  it("folded inventory/purchasing/catalog sections save registry keys; policies + honest notes", async () => {
    setupApi();
    renderPage();
    await screen.findByLabelText("اسم المحل");
    fireEvent.click(screen.getAllByRole("button", { name: /المخزون والطلبات/ }).at(-1));
    fireEvent.click(screen.getByLabelText("حجز تلقائي للطلبات"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/settings/bulk", expect.objectContaining({ body: expect.objectContaining({ settings: { "inventory.auto_reserve": false } }) })));
    fireEvent.click(screen.getAllByRole("button", { name: /سياسات المحل/ }).at(-1));
    const warranty = await screen.findByLabelText("ماذا نقول عن الضمان؟");
    fireEvent.change(warranty, { target: { value: "الضمان 30 يوم" } });
    fireEvent.click(screen.getByText("حفظ سياسة الضمان"));
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/ai/store-policies/warranty", { method: "PUT", body: { content: "الضمان 30 يوم" } }));
    expect(screen.getByText(/مناطق الشحن وأسعارها غير متاحة/)).toBeTruthy();
    expect(screen.getByText(/رفع الشعار غير متاح بعد/)).toBeTruthy();
  });
});
