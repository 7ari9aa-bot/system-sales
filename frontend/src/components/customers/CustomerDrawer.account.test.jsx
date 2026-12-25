// @vitest-environment jsdom
/**
 * Debt/deposit is uncommon in apparel shops (HAMED 2026-12-25): the
 * profile opens on the overview and the account tab exists ONLY on a
 * real nonzero balance, inside the profile — never on the main
 * customers surface and never as a separate screen.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerDrawer from "./CustomerDrawer";

const { apiMock, accessMock } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  accessMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));

const CUSTOMER = { id: "c-1", name: "أحمد سمير", phone: "01001234567", is_blocked: false, account_balance: "250.00" };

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
        customer: { ...CUSTOMER, account_balance: globalThis.__mockBalance ?? "250.00" }, orders: [], timeline: [], identities: [],
        tags: [], notes: [], returns: [{ id: "r1", number: "POS-RET-1", amount: "450" }],
        preferences: { sizes: ["XL", "L"], colors: ["أسود"] },
        last_items: [{ title: "قميص كتان", size: "XL", color: "أسود", quantity: 1, created_at: "2026-12-20T10:00:00Z" }],
        merge_pending: 1,
        payments: {}, stats: { orders_total: 3, last_order_at: "2026-12-20T10:00:00Z" },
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

test("real balance: overview first, account tab inside the profile", async () => {
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={CUSTOMER} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );

  const accountTab = screen.getByRole("tab", { name: "حساب العميل (دين/عربون)" });
  expect(accountTab.getAttribute("aria-selected")).toBe("false");
  expect(screen.getByRole("tab", { name: "نظرة عامة" }).getAttribute("aria-selected")).toBe("true");
  fireEvent.click(accountTab);

  // Balance + statement + settlement inside the profile tab.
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

test("zero balance: no account tab at all", async () => {
  globalThis.__mockBalance = "0";
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={{ ...CUSTOMER, account_balance: "0" }} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );
  expect(await screen.findByRole("tab", { name: "نظرة عامة" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "حساب العميل (دين/عربون)" })).toBeNull();
  delete globalThis.__mockBalance;
});

test("overview is organised apparel read: taste, last items, returns, consent, merge", async () => {
  render(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={CUSTOMER} onClose={() => {}} onCustomerUpdated={() => {}} />
    </I18nProvider>,
  );
  expect(await screen.findByText("من مشترياته: مقاسات وألوان وآخر قطع")).toBeTruthy();
  expect(screen.getByText("قميص كتان")).toBeTruthy();
  expect(screen.getAllByText("XL").length).toBeGreaterThan(0);
  expect(screen.getByText(/اشترى 3 مرة/)).toBeTruthy();
  expect(screen.getByText(/1 مرتجع/)).toBeTruthy();
  expect(screen.getByText("موافقات التواصل")).toBeTruthy();
  expect(screen.getByRole("link", { name: "مراجعة الدمج" })).toBeTruthy();
});
