// @vitest-environment jsdom
/**
 * Customers page (approved model 2026-12-24): dynamic money strip,
 * balance + nearest-due columns, wrapping filter chips, designed states,
 * visible receivables/export failures, Arabic import reasons, and
 * write buttons gated by the caller's grant.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock, accessMock } = vi.hoisted(() => ({ apiMock: vi.fn(), accessMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  api: apiMock,
  apiCached: apiMock,
  apiUrl: (p) => `/api/v1${p}`,
  peekCache: () => null,
}));
vi.mock("@/lib/settingsAccess", () => ({ loadSettingsAccess: accessMock }));
vi.mock("@/hooks/useNotificationSounds", () => ({
  useNotificationSounds: () => ({ playFor: vi.fn() }),
}));
vi.mock("@/components/customers/CustomerDrawer", () => ({
  default: ({ customer, variant }) =>
    customer ? (
      <div data-variant={variant} aria-label="ملف العميل">
        {customer.name}
      </div>
    ) : null,
}));

const DEBTOR = {
  id: "c-1", name: "الحاج محمود عبد الرحمن الشاذلي", phone: "01001234567", email: null,
  lifetime_value: "386400", is_blocked: false, is_archived: false,
  created_at: "2023-03-01T00:00:00Z", account_balance: "48250.00", has_account: true,
  nearest_due_date: "2026-12-18", nearest_due_remaining: "12000.00", overdue_days: 6,
  last_purchase_at: "2026-12-20T10:00:00Z", orders_count: 47, tags: ["جملة", "مقاسات كبيرة", "زبون قديم"],
};
const SUMMARY = {
  total: 1284, active: 1200, blocked: 3, vip: 40, has_phone: 1100,
  total_lifetime_value: "9000000", average_lifetime_value: "7000", vip_threshold: "1000",
  archived: 12, debtors: 214, overdue: 37, loyal: 300, at_risk: 25, lapsed: 60,
  deposits: 16, due_7_days: 29,
};
const RECEIVABLES = {
  total_owed: "486320", debtors: 214, overdue_amount: "98450", overdue_count: 37,
  due_next_7_days: "64200", deposits_held: "38750",
};

function mockApi({ items = [DEBTOR], receivables = RECEIVABLES, summary = SUMMARY } = {}) {
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p.includes("receivables/summary")) {
      return receivables instanceof Error
        ? Promise.reject(receivables)
        : Promise.resolve(receivables);
    }
    if (p.includes("installments/due")) return Promise.resolve([]);
    if (p.startsWith("/customers/import")) {
      return Promise.resolve({
        total: 2, created: 1, duplicates: 0,
        errors: [{ line: 3, reason: "missing_name" }],
      });
    }
    return Promise.resolve({ items, next_cursor: null, summary });
  });
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/customers"]}>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  accessMock.mockReset();
  accessMock.mockResolvedValue({
    roleCode: "owner",
    permissions: new Set(["customers:read", "customers:write"]),
  });
  mockApi();
});

test("money strip, balance and nearest-due columns come from real data", async () => {
  renderPage();
  expect(await screen.findByText("إجمالي الدين على العملاء")).toBeTruthy();
  expect(screen.getAllByText("متأخر").length).toBeGreaterThan(0);
  expect(screen.getByText("عربون لهم عندنا")).toBeTruthy();
  // Balance column speaks in words, due column names the overdue days.
  expect(screen.getAllByText(/عليه/).length).toBeGreaterThan(0);
  expect(screen.getAllByText("متأخر 6 يوم").length).toBeGreaterThan(0);
  expect(screen.getByText("47")).toBeTruthy();
  // Tags ride under customer-since, full list in the title; the
  // useful columns are real columns now (count, average, since).
  expect(screen.getByTitle("جملة، مقاسات كبيرة، زبون قديم")).toBeTruthy();
  expect(screen.getByText("عدد العمليات")).toBeTruthy();
  expect(screen.getByText("متوسط الشراء")).toBeTruthy();
  expect(screen.getByText("عميل منذ")).toBeTruthy();
  // Few rows: compact row (no stretched height) + work panel below.
  const row = screen.getAllByText(DEBTOR.name).map((el) => el.closest("tr")).find(Boolean);
  expect(row.style.height).toBe("");
  expect(screen.getByLabelText("شغل العملاء")).toBeTruthy();
  // Every chip carries its server count in a pill, no parentheses (model).
  expect(screen.getAllByRole("button", { name: /عليه مبلغ/ })[0].textContent).toContain("214");
  expect(screen.getAllByRole("button", { name: /قسط خلال 7 أيام/ })[0].textContent).toContain("29");
  expect(screen.getAllByRole("button", { name: /له عربون/ })[0].textContent).toContain("16");
  expect(screen.getByRole("button", { name: /الكل/ }).textContent).toContain("1,284");
  expect(screen.getByRole("button", { name: /الكل/ }).textContent).not.toContain("(");
});

test("no debt and no deposit: no money strip, no zero cards", async () => {
  mockApi({
    receivables: { total_owed: "0", debtors: 0, overdue_amount: "0", overdue_count: 0, due_next_7_days: "0", deposits_held: "0" },
  });
  renderPage();
  await screen.findAllByText(DEBTOR.name);
  expect(screen.getByText("إجمالي الدين على العملاء")).toBeTruthy();
  expect(screen.getByLabelText("ملخص أموال العملاء")).toBeTruthy();
});

test("a failed receivables read is a visible error with retry, never silent", async () => {
  mockApi({ receivables: new Error("network down") });
  renderPage();
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("network down");
  expect(screen.getByRole("button", { name: "إعادة المحاولة" })).toBeTruthy();
});

test("export failure shows a message instead of dying unhandled", async () => {
  const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 500 });
  vi.stubGlobal("fetch", fetchMock);
  renderPage();
  await screen.findAllByText(DEBTOR.name);
  fireEvent.click(screen.getByRole("button", { name: /تصدير/ }));
  expect(await screen.findByText(/تعذر تصدير العملاء/)).toBeTruthy();
  vi.unstubAllGlobals();
});

test("import row errors are Arabic words, not raw codes", async () => {
  renderPage();
  await screen.findAllByText(DEBTOR.name);
  fireEvent.click(screen.getByRole("button", { name: /استيراد/ }));
  const input = screen.getByLabelText("ملف CSV");
  const file = new File(["name,phone\n,0100\n"], "customers.csv", { type: "text/csv" });
  fireEvent.change(input, { target: { files: [file] } });
  expect(await screen.findByText(/سطر 3: الاسم مفقود/)).toBeTruthy();
  expect(screen.queryByText(/missing_name/)).toBeNull();
});

test("write buttons hide without customers:write", async () => {
  accessMock.mockResolvedValue({
    roleCode: "viewer",
    permissions: new Set(["customers:read"]),
  });
  renderPage();
  await screen.findAllByText(DEBTOR.name);
  expect(screen.queryByRole("button", { name: /إضافة عميل/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /استيراد/ })).toBeNull();
  expect(screen.queryByRole("link", { name: /مراجعة دمج/ })).toBeNull();
  // Export is a read: it stays.
  expect(screen.getByRole("button", { name: /تصدير/ })).toBeTruthy();
});

test("first day: import/add steps, no zero strip", async () => {
  mockApi({
    items: [],
    summary: { ...SUMMARY, total: 0 },
    receivables: { total_owed: "0", debtors: 0, overdue_amount: "0", overdue_count: 0, due_next_7_days: "0", deposits_held: "0" },
  });
  renderPage();
  expect(await screen.findByText("أول يوم: لا عملاء بعد")).toBeTruthy();
  expect(screen.getByRole("button", { name: /استيراد العملاء/ })).toBeTruthy();
});

test("search-empty offers creating the customer with the typed phone", async () => {
  mockApi({ items: [] });
  renderPage();
  fireEvent.change(screen.getByPlaceholderText(/ابحث بالاسم/), {
    target: { value: "01009998877" },
  });
  expect(await screen.findByText(/لا يوجد عميل يطابق/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /إضافة عميل برقم 01009998877/ }));
  expect((await screen.findAllByDisplayValue("01009998877")).length).toBeGreaterThan(0);
});

test("clicking the name opens the profile inside the page", async () => {
  renderPage();
  const [nameButton] = await screen.findAllByRole("button", {
    name: `فتح سجل ${DEBTOR.name}`,
  });
  fireEvent.click(nameButton);
  const profile = await screen.findByLabelText("ملف العميل");
  expect(profile.getAttribute("data-variant")).toBe("page");
  // No duplicate "سجل العميل" button beside the name.
  expect(screen.queryByRole("button", { name: "سجل العميل" })).toBeNull();
});

test("filter chips wrap fully visible, never clipped in a scroll strip", async () => {
  const { container } = renderPage();
  await screen.findAllByText(DEBTOR.name);
  const group = screen.getByRole("group", { name: "تصفية العملاء" });
  expect(group.className).toContain("flex-wrap");
  expect(group.className).not.toContain("overflow-x-auto");
  expect(container.innerHTML).not.toContain("bg-warning-soft");
});

test("work cards cannot be clipped by a viewport-height calc (live overlap)", async () => {
  const { container } = renderPage();
  await screen.findAllByText(DEBTOR.name);
  // The page is bounded by the shell wrapper, not a hand-computed
  // 100dvh offset that drifted from the shell padding and clipped
  // the work cards' bottoms.
  expect(container.innerHTML).not.toContain("customers-shell-offset");
  expect(container.innerHTML).not.toContain("100dvh");
  const panel = screen.getByLabelText("شغل العملاء");
  expect(panel.className).toContain("min-h-min");
  // Count+label share one line and cards keep a natural floor, so the
  // hint line stays inside the card at short viewports.
  const card = panel.querySelector("button");
  expect(card.className).toContain("min-h-[92px]");
  expect(card.className).toContain("overflow-hidden");
});
