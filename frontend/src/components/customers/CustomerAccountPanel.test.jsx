// @vitest-environment jsdom
/**
 * حساب العميل (دين/عربون) inside the customer profile: balance words must say who
 * owes whom, a posting is confirmed by customer + amount + resulting
 * balance before it is sent, carries one Idempotency-Key per intention,
 * and the controls follow the backend permission names.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerAccountPanel from "./CustomerAccountPanel";

const { apiMock, accessMock } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  accessMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));

const CUSTOMER = { id: "c-1", name: "أحمد سمير", phone: "01001234567", is_blocked: false };
const ACCOUNT = {
  customer_id: "c-1",
  credit_limit: "1000.00",
  note: null,
  balance: "250.00",
  owes: "250.00",
  credit_held: "0.00",
  available_credit: "750.00",
};
const STATEMENT = [
  {
    id: "e-2", seq: 2, entry_type: "payment", amount: "-50.00",
    balance_after: "250.00", order_id: null, reverses_entry_id: null,
    reason: null, created_at: "2026-12-20T10:00:00Z",
  },
  {
    id: "e-1", seq: 1, entry_type: "charge", amount: "300.00",
    balance_after: "300.00", order_id: "o-1", reverses_entry_id: null,
    reason: null, created_at: "2026-12-19T10:00:00Z",
  },
];

function mockApi({ account = ACCOUNT, statement = STATEMENT } = {}) {
  apiMock.mockImplementation((path, opts = {}) => {
    const p = String(path);
    if (p === "/customer-accounts/c-1" && !opts.method) {
      if (account === null) {
        return Promise.reject(Object.assign(new Error("هذا العميل ليس له حساب آجل"), { status: 404 }));
      }
      return Promise.resolve(account);
    }
    if (p.startsWith("/customer-accounts/c-1/statement")) return Promise.resolve(statement);
    if (p === "/customer-accounts/c-1/installments") return Promise.resolve([]);
    if (opts.method === "PUT") return Promise.resolve({ ...ACCOUNT, credit_limit: opts.body.credit_limit });
    if (opts.method === "POST") {
      return Promise.resolve({ id: "e-3", entry_type: "payment", amount: "-100.00", balance_after: "150.00" });
    }
    return Promise.reject(new Error(`unexpected ${p}`));
  });
}

function renderPanel() {
  return render(
    <I18nProvider forceLang="ar">
      <CustomerAccountPanel customerId={CUSTOMER.id} customerName={CUSTOMER.name} />
    </I18nProvider>,
  );
}

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  accessMock.mockReset();
  accessMock.mockResolvedValue({
    roleCode: "owner",
    permissions: new Set(["customers:read", "customers:write", "pos:override"]),
  });
  mockApi();
});

test("the balance says دين عليه and the statement names each movement", async () => {
  renderPanel();
  expect(await screen.findByText("دين عليه")).toBeTruthy();
  expect(screen.getAllByText(/250/).length).toBeGreaterThan(0);
  expect(await screen.findByText("بيع آجل (دين)")).toBeTruthy();
  expect(screen.getByText("سداد")).toBeTruthy();
  expect(screen.getByText(/الرصيد بعدها:.*250.*دين عليه/)).toBeTruthy();
});

test("a deposit balance reads عربون له, never a negative debt", async () => {
  mockApi({
    account: { ...ACCOUNT, balance: "-200.00", owes: "0.00", credit_held: "200.00", available_credit: "1200.00" },
    statement: [{
      id: "e-1", seq: 1, entry_type: "deposit", amount: "-200.00",
      balance_after: "-200.00", order_id: null, reverses_entry_id: null,
      reason: null, created_at: "2026-12-19T10:00:00Z",
    }],
  });
  renderPanel();
  expect(await screen.findByText("عربون له عند المحل")).toBeTruthy();
  expect(screen.getByText("عربون مستلم")).toBeTruthy();
});

test("a payment is confirmed by name, amount and resulting balance, then posts once with a key", async () => {
  renderPanel();
  await screen.findByText("دين عليه");
  fireEvent.change(screen.getByLabelText("المبلغ"), { target: { value: "100" } });
  fireEvent.click(screen.getByRole("button", { name: "مراجعة وتأكيد" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("أحمد سمير");
  expect(dialog.textContent).toContain("100");
  expect(dialog.textContent).toContain("250");
  expect(dialog.textContent).toContain("150");
  fireEvent.click(screen.getByRole("button", { name: "تأكيد الترحيل" }));
  await waitFor(() => {
    const post = apiMock.mock.calls.find(([, o]) => o?.method === "POST");
    expect(post).toBeTruthy();
    expect(post[0]).toBe("/customer-accounts/c-1/payments");
    expect(post[1].body).toEqual({ amount: "100.00" });
    expect(post[1].headers["Idempotency-Key"]).toBeTruthy();
  });
  expect(await screen.findByText(/سُجّل السداد على حساب أحمد سمير/)).toBeTruthy();
});

test("paying more than the debt is refused before anything is sent", async () => {
  renderPanel();
  await screen.findByText("دين عليه");
  fireEvent.change(screen.getByLabelText("المبلغ"), { target: { value: "300" } });
  fireEvent.click(screen.getByRole("button", { name: "مراجعة وتأكيد" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("أكبر من الدين");
  expect(apiMock.mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
});

test("no account yet: the screen says so and opening one sends the limit", async () => {
  mockApi({ account: null });
  renderPanel();
  expect(await screen.findByText("هذا العميل ليس له حساب آجل بعد")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("حد الائتمان"), { target: { value: "500" } });
  fireEvent.click(screen.getByRole("button", { name: "فتح الحساب" }));
  await waitFor(() => {
    const put = apiMock.mock.calls.find(([, o]) => o?.method === "PUT");
    expect(put[0]).toBe("/customer-accounts/c-1");
    expect(put[1].body.credit_limit).toBe("500.00");
  });
});

test("a cashier takes money but never sees terms or manual adjustments", async () => {
  accessMock.mockResolvedValue({
    roleCode: "cashier",
    permissions: new Set(["customers:read", "customers:write"]),
  });
  renderPanel();
  await screen.findByText("دين عليه");
  expect(screen.getByRole("tab", { name: "سداد من الدين" })).toBeTruthy();
  expect(screen.getByRole("tab", { name: "استلام عربون" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "تسوية يدوية" })).toBeNull();
  expect(screen.queryByText("شروط الحساب")).toBeNull();
});

test("Escape cancels the confirmation without posting", async () => {
  renderPanel();
  await screen.findByText("دين عليه");
  fireEvent.change(screen.getByLabelText("المبلغ"), { target: { value: "100" } });
  fireEvent.click(screen.getByRole("button", { name: "مراجعة وتأكيد" }));
  expect(await screen.findByRole("dialog")).toBeTruthy();
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(apiMock.mock.calls.some(([, o]) => o?.method === "POST")).toBe(false);
});

test("account cards sit on white, not the warm tinted surface", async () => {
  const { container } = renderPanel();
  await screen.findByText("دين عليه");
  const balance = screen.getByLabelText("رصيد الحساب");
  // HAMED 2026-12-24: white background, natural neutrals — the beige
  // warning tint on every card is gone.
  expect(balance.className).toContain("bg-card");
  expect(container.innerHTML).not.toContain("bg-warning-soft");
  // No fixed scroll area: the statement grows with its rows.
  expect(container.querySelector('[class*="overflow-y-scroll"], [class*="overflow-scroll"]')).toBeNull();
});

test("a collection notifies the profile/list to refresh money counters", async () => {
  const onMoneyChanged = vi.fn();
  render(
    <I18nProvider forceLang="ar">
      <CustomerAccountPanel
        customerId={CUSTOMER.id}
        customerName={CUSTOMER.name}
        onMoneyChanged={onMoneyChanged}
      />
    </I18nProvider>,
  );
  await screen.findByText("دين عليه");
  fireEvent.change(screen.getByLabelText("المبلغ"), { target: { value: "100" } });
  fireEvent.click(screen.getByRole("button", { name: "مراجعة وتأكيد" }));
  fireEvent.click(await screen.findByRole("button", { name: "تأكيد الترحيل" }));
  await waitFor(() => expect(onMoneyChanged).toHaveBeenCalledTimes(1));
});
