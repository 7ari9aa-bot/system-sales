// @vitest-environment jsdom
/**
 * Load-older (item 7) and redacted profile (P0): paging older orders
 * must stay on the orders tab, walk by offset past 100, and show the
 * returns total; a pii_redacted record says "hidden", never "none",
 * and saving the name must not echo blank phone/email over the real
 * values.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerDrawer from "./CustomerDrawer";

const { apiMock, accessMock } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  accessMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));

const CUSTOMER = { id: "c-1", name: "أحمد سمير", phone: "01001234567", is_blocked: false, account_balance: "0" };

function order(n) {
  return { id: `o-${n}`, number: `POS-${n}`, status: "paid", grand_total: "100", created_at: "2026-12-20T10:00:00Z" };
}
function ret(n) {
  return { id: `r-${n}`, number: `POS-RET-${n}`, order_number: `POS-${n}`, amount: "50", created_at: "2026-12-21T10:00:00Z" };
}
function recordPage({ orders, returns, redacted = false }) {
  return {
    customer: redacted
      ? { id: "c-1", name: "أحمد سمير", phone: null, email: null, pii_redacted: true, account_balance: "0", extra: {} }
      : { ...CUSTOMER },
    orders, returns, timeline: [], identities: [], tags: [], notes: [],
    preferences: { sizes: [], colors: [] }, last_items: [], merge_pending: 0,
    payments: { orders_total: "300", refunded_total: "150" },
    stats: { orders_total: 130, returns_total: 3, last_order_at: null },
  };
}

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  accessMock.mockReset();
  accessMock.mockResolvedValue({
    roleCode: "staff",
    permissions: new Set(["customers:read", "customers:write"]),
  });
});

test("load older orders stays on the tab and pages by offset past 100", async () => {
  const first = Array.from({ length: 50 }, (_, i) => order(130 - i));
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p.includes("/360") && p.includes("orders_offset=50")) {
      return Promise.resolve(recordPage({
        orders: Array.from({ length: 50 }, (_, i) => order(80 - i)),
        returns: [ret(1)],
      }));
    }
    if (p.includes("/360")) {
      return Promise.resolve(recordPage({ orders: first, returns: [ret(3), ret(2)] }));
    }
    if (p.startsWith("/privacy/consents")) return Promise.resolve([]);
    return Promise.reject(new Error(`unexpected ${p}`));
  });
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={CUSTOMER} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: /الطلبات/ }));
  expect(await screen.findByText("#POS-130")).toBeTruthy();
  // Returns header names the total, not the loaded page.
  expect(screen.getByText(/المرتجعات \(3\) — معروض 2/)).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "تحميل طلبات أقدم" }));

  // Still on the orders tab, older rows appended, nothing blanked.
  expect(await screen.findByText("#POS-80")).toBeTruthy();
  expect(screen.getByText("#POS-130")).toBeTruthy();
  expect(screen.getByRole("tab", { name: /الطلبات/ }).getAttribute("aria-selected")).toBe("true");
  expect(screen.getByText(/الطلبات \(130\) — معروض 100/)).toBeTruthy();
  const pagingCall = apiMock.mock.calls.map(([p]) => String(p)).find((p) => p.includes("orders_offset"));
  expect(pagingCall).toContain("limit=50");
  expect(pagingCall).toContain("returns_offset=2");
  expect(pagingCall).not.toContain("?limit=100");
});

test("load older failure is inline and keeps the loaded record", async () => {
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p.includes("orders_offset")) return Promise.reject(new Error("الشبكة وقعت"));
    if (p.includes("/360")) {
      return Promise.resolve(recordPage({ orders: [order(2)], returns: [] }));
    }
    if (p.startsWith("/privacy/consents")) return Promise.resolve([]);
    return Promise.reject(new Error(`unexpected ${p}`));
  });
  // orders_total says 130 in the fixture, so the button is offered.
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={CUSTOMER} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: /الطلبات/ }));
  fireEvent.click(await screen.findByRole("button", { name: "تحميل طلبات أقدم" }));
  expect(await screen.findByText("الشبكة وقعت")).toBeTruthy();
  expect(screen.getByText("#POS-2")).toBeTruthy();
  expect(screen.getByRole("tab", { name: /الطلبات/ }).getAttribute("aria-selected")).toBe("true");
});

test("redacted profile says hidden, and name save sends no blank contacts", async () => {
  apiMock.mockImplementation((path, opts = {}) => {
    const p = String(path);
    if (p.includes("/360")) {
      return Promise.resolve(recordPage({ orders: [], returns: [], redacted: true }));
    }
    if (p.startsWith("/privacy/consents")) return Promise.resolve([]);
    if (opts.method === "PATCH") {
      return Promise.resolve({ id: "c-1", name: opts.body.name, phone: null, email: null });
    }
    return Promise.reject(new Error(`unexpected ${p}`));
  });
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={{ ...CUSTOMER, phone: null }} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );
  expect((await screen.findAllByText(/بيانات التواصل مخفية/)).length).toBeGreaterThan(0);
  expect(screen.queryByText("بدون رقم هاتف")).toBeNull();
  expect(screen.getByText(/الملاحظات الداخلية مخفية/)).toBeTruthy();
  expect(screen.getByText(/العناوين مخفية/)).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "تعديل" }));
  const phoneInput = document.querySelector('input[type="tel"]');
  expect(phoneInput.disabled).toBe(true);
  fireEvent.click(screen.getAllByRole("button", { name: "حفظ" }).at(-1));
  await waitFor(() => {
    const patch = apiMock.mock.calls.find(([, o]) => o?.method === "PATCH");
    expect(patch).toBeTruthy();
    expect(patch[1].body).toEqual({ name: "أحمد سمير" });
  });
});
