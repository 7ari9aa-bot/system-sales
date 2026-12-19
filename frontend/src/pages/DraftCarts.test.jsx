// @vitest-environment jsdom
/**
 * Merchant draft carts: only active branches are offered as pickup points,
 * delivery names no pickup point, and bounds are checked before the server.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import DraftCarts from "./DraftCarts";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  getWorkspaceScope: () => ({}),
  api: apiMock,
  apiCached: apiMock,
  peekCache: () => null,
}));

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/orders/draft-carts" && !opts?.method) return Promise.resolve({ items: [] });
    if (p === "/warehouses") {
      return Promise.resolve([
        { id: "w-1", name: "فرع مفتوح", is_active: true },
        { id: "w-2", name: "فرع مغلق", is_active: false },
      ]);
    }
    if (p.startsWith("/products/page")) {
      return Promise.resolve({
        items: [
          {
            id: "p-1",
            title: "قميص",
            variants: [
              { id: "v-1", price: "100.00", is_active: true, option_values: { size: "L" } },
              { id: "v-2", price: "100.00", is_active: false, option_values: { size: "S" } },
            ],
          },
        ],
      });
    }
    if (p === "/orders/draft-carts" && opts?.method === "POST") {
      return Promise.resolve({ checkout_path: "/checkout/tok-9" });
    }
    return Promise.resolve({});
  });
});

function renderPage() {
  return render(
    <I18nProvider forceLang="ar">
      <DraftCarts />
    </I18nProvider>
  );
}

test("inactive branches and variants are not offered; delivery names no pickup point", async () => {
  renderPage();
  await screen.findByText("فرع مفتوح");
  expect(screen.queryByText("فرع مغلق")).toBeNull();

  fireEvent.change(screen.getByPlaceholderText("اسم المنتج أو رمز الصنف"), {
    target: { value: "قميص" },
  });
  await screen.findByText(/قميص — L/);
  expect(screen.queryByText(/قميص — S/)).toBeNull();
  fireEvent.click(screen.getByText("إضافة"));

  fireEvent.change(screen.getByLabelText("طريقة الاستلام المقترحة"), {
    target: { value: "delivery" },
  });
  expect(screen.queryByLabelText("فرع الاستلام")).toBeNull();
  fireEvent.click(screen.getByText("إنشاء رابط الإتمام"));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) => String(p) === "/orders/draft-carts" && opts?.method === "POST"
      )
    ).toBe(true)
  );
  const createCall = apiMock.mock.calls.find(
    ([p, opts]) => String(p) === "/orders/draft-carts" && opts?.method === "POST"
  );
  expect(createCall[1].body.fulfillment_type).toBe("delivery");
  expect(createCall[1].body.pickup_point_id).toBeNull();
});

test("an out-of-range validity blocks creation before the server", async () => {
  renderPage();
  await screen.findByText("فرع مفتوح");
  fireEvent.change(screen.getByLabelText("صلاحية الرابط بالساعات"), {
    target: { value: "721" },
  });
  await screen.findByText("الصلاحية بين ساعة و٧٢٠ ساعة.");
  expect(screen.getByText("إنشاء رابط الإتمام").closest("button").disabled).toBe(true);
});
