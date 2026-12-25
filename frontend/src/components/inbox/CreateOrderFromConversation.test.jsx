// @vitest-environment jsdom
/**
 * A3: «إنشاء طلب» from an inbox conversation books through POST /orders
 * with the conversation's customer/channel/conversation_id and one
 * Idempotency-Key per form opening, warns about an open order already on
 * the chat, and sends nothing to the customer.
 */
import React from "react";
import { expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CreateOrderFromConversation from "./CreateOrderFromConversation";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/settingsAccess", () => ({
  loadSettingsAccess: () =>
    Promise.resolve({ roleCode: "owner", permissions: new Set(["orders:write"]) }),
}));

const conversation = {
  id: "conv-1",
  customerId: "cust-1",
  customer: "منى",
  channel: "whatsapp",
  phone: "+20 101 234 5678",
};

beforeEach(() => {
  localStorage.setItem("salesos.lang", "ar");
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    if (path === "/warehouses") return Promise.resolve([{ id: "wh-1", name: "الرئيسي", is_active: true }]);
    if (path.startsWith("/orders?conversation_id=")) {
      return Promise.resolve({ items: [{ id: "o-0", number: "ORD-9", status: "pending" }] });
    }
    if (path.startsWith("/products/page")) {
      return Promise.resolve({
        items: [
          {
            id: "p-1",
            title: "فستان",
            variants: [{ id: "v-1", is_active: true, price: "450", available: 3, option_values: { size: "M" } }],
          },
        ],
      });
    }
    if (path.startsWith("/customers/cust-1/refusal-history")) {
      return Promise.resolve({
        full: 1, partial: 0, total: 1, recent_180d: 1,
        warn: true, strong_warn: false, fee_due: "60.00", events: [],
      });
    }
    if (path === "/orders/deposit-quote" && opts?.method === "POST") {
      return Promise.resolve({ deposit: "90.00", deposit_type: "percentage" });
    }
    if (path === "/orders" && opts?.method === "POST") {
      return Promise.resolve({ id: "o-1", number: "ORD-10", grand_total: "510.00" });
    }
    return Promise.resolve({});
  });
});

afterEach(() => cleanup());

test("books a delivery order from the chat with a duplicate warning and idempotency key", async () => {
  render(
    <I18nProvider>
      <CreateOrderFromConversation conversation={conversation} channel="whatsapp" />
    </I18nProvider>
  );

  fireEvent.click(await screen.findByRole("button", { name: /إنشاء طلب/ }));
  // The open order already on this chat is named before creating another.
  expect(await screen.findByText(/ORD-9/)).toBeTruthy();

  fireEvent.change(screen.getByLabelText(/ابحث عن منتج/), { target: { value: "فستان" } });
  fireEvent.click(await screen.findByRole("button", { name: /إضافة/ }));
  fireEvent.change(screen.getByLabelText(/عنوان التوصيل/), {
    target: { value: "12 شارع التحرير" },
  });
  fireEvent.change(screen.getByLabelText(/المحافظة/), { target: { value: "القاهرة" } });
  fireEvent.change(screen.getByLabelText(/رسوم الشحن/), { target: { value: "60" } });
  // Refusal history and the required deposit are named before booking.
  expect(await screen.findByText(/رفض الاستلام عند الباب/)).toBeTruthy();
  expect(await screen.findByText(/العربون المطلوب/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "إنشاء الطلب" }));

  expect(await screen.findByText(/ORD-10/)).toBeTruthy();
  const post = apiMock.mock.calls.find(([path, opts]) => path === "/orders" && opts?.method === "POST");
  expect(post).toBeTruthy();
  expect(post[1].headers["Idempotency-Key"]).toBeTruthy();
  expect(post[1].body).toMatchObject({
    customer_id: "cust-1",
    channel: "whatsapp",
    conversation_id: "conv-1",
    fulfillment_type: "delivery",
    shipping_address: { address: "12 شارع التحرير", governorate: "القاهرة", phone: "01012345678" },
    shipping_total: 60,
    items: [{ variant_id: "v-1", quantity: 1 }],
  });
  // Nothing was sent to the customer: POSTs are the internal deposit
  // quote and the order itself — no message send anywhere.
  const posts = apiMock.mock.calls.filter(([, opts]) => opts?.method === "POST");
  expect(posts.map(([path]) => path).sort()).toEqual(["/orders", "/orders/deposit-quote"]);
  // The duplicate check includes shipped orders still with the courier.
  const dup = apiMock.mock.calls.find(([path]) => path.startsWith("/orders?conversation_id="));
  expect(dup[0]).toContain("shipped");
  await waitFor(() => expect(screen.getByText(/أبلغ العميل/)).toBeTruthy());
});


test("normalizeEgyptianMobile accepts the shapes customers type", async () => {
  const { normalizeEgyptianMobile } = await import("./CreateOrderFromConversation");
  expect(normalizeEgyptianMobile("+201012345678")).toBe("01012345678");
  expect(normalizeEgyptianMobile("0020 101 234 5678")).toBe("01012345678");
  expect(normalizeEgyptianMobile("٠١٠١٢٣٤٥٦٧٨")).toBe("01012345678");
  expect(normalizeEgyptianMobile("12345")).toBe("");
  expect(normalizeEgyptianMobile("")).toBe("");
});
