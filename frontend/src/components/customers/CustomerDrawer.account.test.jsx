// @vitest-environment jsdom
/**
 * Opening a customer's profile shows their account (دين/عربون) first:
 * balance, statement and the settlement form, with no trip to a separate
 * /customers/account screen (HAMED, 2026-12-23).
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerDrawer from "./CustomerDrawer";

const { apiMock, accessMock } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  accessMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));

const CUSTOMER = { id: "c-1", name: "أحمد سمير", phone: "01001234567", is_blocked: false };

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  accessMock.mockReset();
  accessMock.mockResolvedValue({
    roleCode: "owner",
    permissions: new Set(["customers:read", "customers:write", "pos:override"]),
  });
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p.startsWith("/customers/c-1/360")) {
      return Promise.resolve({
        customer: CUSTOMER, orders: [], timeline: [], identities: [],
        tags: [], notes: [], returns: [], payments: {}, stats: { orders_total: 0 },
      });
    }
    if (p === "/customer-accounts/c-1") {
      return Promise.resolve({
        customer_id: "c-1", credit_limit: "1000.00", note: null,
        balance: "250.00", owes: "250.00", credit_held: "0.00",
        available_credit: "750.00",
      });
    }
    if (p.startsWith("/customer-accounts/c-1/statement")) {
      return Promise.resolve([{
        id: "e-1", seq: 1, entry_type: "charge", amount: "250.00",
        balance_after: "250.00", order_id: "o-1", reverses_entry_id: null,
        reason: null, created_at: "2026-12-19T10:00:00Z",
      }]);
    }
    return Promise.reject(new Error(`unexpected ${p}`));
  });
});

test("the profile opens on the account: balance, statement, settlement", async () => {
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={CUSTOMER} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );

  const accountTab = screen.getByRole("tab", { name: "حساب العميل (دين/عربون)" });
  expect(accountTab.getAttribute("aria-selected")).toBe("true");

  // Balance + statement + settlement are there on open, no tab click needed.
  expect(await screen.findByText("دين عليه")).toBeTruthy();
  expect(await screen.findByText("بيع آجل (دين)")).toBeTruthy();
  expect(screen.getByText("كشف الحساب")).toBeTruthy();
  expect(screen.getByLabelText("المبلغ")).toBeTruthy();
  expect(screen.getByRole("button", { name: "مراجعة وتأكيد" })).toBeTruthy();

  // And nothing links out to the old separate account screen.
  expect(document.querySelector('a[href^="/customers/account"]')).toBeNull();

  // Scroll only when data overflows: auto, never a fixed scroll area.
  expect(document.querySelector('[class*="overflow-y-scroll"], [class*="overflow-scroll"]')).toBeNull();
  const body = document.querySelector(".overflow-y-auto");
  expect(body).toBeTruthy();
});
