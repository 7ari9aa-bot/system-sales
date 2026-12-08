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
    <MemoryRouter>
      <ShopSettings />
    </MemoryRouter>,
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

  it("shows the brand name as a placeholder when the shop-name setting is unset", async () => {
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
    await waitFor(() => expect(name.placeholder).toBe("بوتيك النور"));
    expect(name.value).toBe("");
  });

  it("saves the phone the same way", async () => {
    setupApi();
    renderPage();
    const phone = await screen.findByLabelText("رقم تليفون المحل");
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
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("مش هتتحوّل"));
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
    expect(screen.queryByPlaceholderText(/تليفون الفرع/)).toBeNull();
  });

  it("saves the working-hours policy text to the policies endpoint", async () => {
    setupApi();
    renderPage();
    const hours = await screen.findByLabelText("ساعات العمل");
    expect(hours.value).toBe("من 9 الصبح لحد 10 بالليل");
    fireEvent.change(hours, { target: { value: "من 10 الصبح لحد 11 بالليل" } });
    fireEvent.click(screen.getByText("حفظ ساعات العمل"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/ai/store-policies/hours", {
        method: "PUT",
        body: { content: "من 10 الصبح لحد 11 بالليل" },
      }),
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
      if (path === "/settings/bulk") throw new Error("تعذّر الحفظ — جرّب تاني.");
      return {};
    });
    renderPage();
    const name = await screen.findByLabelText("اسم المحل");
    fireEvent.change(name, { target: { value: "اسم جديد" } });
    fireEvent.blur(name);
    expect(await screen.findByText("تعذّر الحفظ — جرّب تاني.")).toBeTruthy();
  });
});
