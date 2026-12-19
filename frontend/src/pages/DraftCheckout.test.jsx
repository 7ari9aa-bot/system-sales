// @vitest-environment jsdom
/**
 * Public draft-cart checkout: the basket and prices come from the server,
 * the customer chooses pickup or delivery, and no payment is claimed.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import DraftCheckout from "./DraftCheckout";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  getWorkspaceScope: () => ({}),
  api: apiMock,
  apiCached: apiMock,
  peekCache: () => null,
}));

const basket = {
  status: "open",
  shop_name: "متجر الأمل",
  currency: "SAR",
  items: [
    {
      variant_id: "v-1",
      title: "قميص",
      option_values: { size: "L", color: "أبيض" },
      quantity: 2,
      unit_price: "130.00",
      line_total: "260.00",
      stock: 5,
      available: true,
    },
  ],
  subtotal: "260.00",
  customer: { name: "منى", phone: "+201001234567" },
  fulfillment_type: "pickup",
  pickup_point_id: "w-1",
  pickup_points: [
    { id: "w-1", name: "فرع المعادي", address: "شارع ٩", can_fulfill: true },
    { id: "w-2", name: "فرع بعيد", address: null, can_fulfill: false },
  ],
  note: null,
  expires_at: new Date(Date.now() + 86400000).toISOString(),
  order: null,
};

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/public/draft-carts/tok-1" && !opts?.method) return Promise.resolve(basket);
    if (p === "/public/draft-carts/tok-1/checkout") {
      return Promise.resolve({
        order_id: "o-1",
        number: "1001",
        status: "pending",
        currency: "SAR",
        subtotal: "260.00",
        grand_total: "260.00",
        fulfillment_type: opts.body.fulfillment_type,
        pickup_point_id: "w-1",
        pickup_point_name: "فرع المعادي",
        pickup_point_address: "شارع ٩",
        already_completed: false,
      });
    }
    return Promise.resolve({});
  });
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/checkout/tok-1"]}>
      <I18nProvider forceLang="ar">
        <Routes>
          <Route path="/checkout/:token" element={<DraftCheckout />} />
        </Routes>
      </I18nProvider>
    </MemoryRouter>
  );
}

test("shows the server basket and books a pickup order without a price field", async () => {
  renderPage();
  await screen.findByText("متجر الأمل");
  expect(screen.getByText("قميص")).toBeTruthy();
  expect(screen.getByText(/لا يُطلب منك الدفع عبر هذه الصفحة/)).toBeTruthy();

  fireEvent.click(screen.getByText("إتمام الطلب"));
  await screen.findByText("تم استلام طلبك");
  expect(screen.getByText(/فرع المعادي/)).toBeTruthy();
  expect(screen.getByText(/لم يتم تحصيل أي مبلغ/)).toBeTruthy();

  const checkoutCall = apiMock.mock.calls.find(([p]) => String(p).endsWith("/checkout"));
  expect(checkoutCall[1].body).toEqual({
    customer: { name: "منى", phone: "+201001234567" },
    fulfillment_type: "pickup",
    pickup_point_id: "w-1",
    shipping_address: null,
  });
});

test("an expired link says so and offers no checkout", async () => {
  apiMock.mockImplementation(() => Promise.resolve({ ...basket, status: "expired" }));
  renderPage();
  await screen.findByText(/انتهت صلاحية هذا الرابط/);
  expect(screen.queryByText("إتمام الطلب")).toBeNull();
});

test("delivery asks for an address and sends no pickup point", async () => {
  renderPage();
  await screen.findByText("متجر الأمل");
  fireEvent.click(screen.getByText("التوصيل إلى عنواني"));
  fireEvent.change(screen.getByLabelText("العنوان"), { target: { value: "١٢ شارع التحرير" } });
  fireEvent.click(screen.getByText("إتمام الطلب"));
  await waitFor(() =>
    expect(apiMock.mock.calls.some(([p]) => String(p).endsWith("/checkout"))).toBe(true)
  );
  const checkoutCall = apiMock.mock.calls.find(([p]) => String(p).endsWith("/checkout"));
  expect(checkoutCall[1].body.fulfillment_type).toBe("delivery");
  expect(checkoutCall[1].body.pickup_point_id).toBeNull();
  expect(checkoutCall[1].body.shipping_address).toEqual({ address: "١٢ شارع التحرير" });
});

test("a refused checkout shows the server reason and keeps the typed details", async () => {
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/public/draft-carts/tok-1" && !opts?.method) return Promise.resolve(basket);
    if (p === "/public/draft-carts/tok-1/checkout") {
      return Promise.reject(
        Object.assign(new Error("لا تتوفر الكمية المطلوبة من أحد الأصناف حاليًا"), {
          status: 409,
        })
      );
    }
    return Promise.resolve({});
  });
  renderPage();
  await screen.findByText("متجر الأمل");
  fireEvent.change(screen.getByLabelText("الاسم"), { target: { value: "سارة" } });
  fireEvent.click(screen.getByText("إتمام الطلب"));
  await screen.findByText("لا تتوفر الكمية المطلوبة من أحد الأصناف حاليًا");
  // The refresh after refusal must not wipe the form or the reason.
  expect(screen.getByLabelText("الاسم").value).toBe("سارة");
  expect(screen.getByText("إتمام الطلب")).toBeTruthy();
});

test("a preset branch that cannot fill the basket is not the default", async () => {
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/public/draft-carts/tok-1" && !opts?.method) {
      return Promise.resolve({
        ...basket,
        pickup_points: [
          { id: "w-1", name: "فرع المعادي", address: "شارع ٩", can_fulfill: false },
          { id: "w-2", name: "فرع بعيد", address: null, can_fulfill: true },
        ],
      });
    }
    return Promise.resolve({});
  });
  renderPage();
  await screen.findByText("متجر الأمل");
  expect(screen.getByLabelText("فرع الاستلام").value).toBe("w-2");
});
