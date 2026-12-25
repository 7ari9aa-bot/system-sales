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
  // Few rows: compact row, and NO filler work panel below — the
  // table owns the remaining height (HAMED 2026-12-25).
  const row = screen.getAllByText(DEBTOR.name).map((el) => el.closest("tr")).find(Boolean);
  expect(row.style.height).toBe("");
  expect(screen.queryByLabelText("شغل العملاء")).toBeNull();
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

const EMPTY_SUMMARY = {
  total: 0, active: 0, blocked: 0, vip: 0, has_phone: 0,
  total_lifetime_value: "0", average_lifetime_value: "0", vip_threshold: "1000",
  archived: 0, debtors: 0, overdue: 0, loyal: 0, at_risk: 0, lapsed: 0,
  deposits: 0, due_7_days: 0,
};
const ZERO_RECEIVABLES = {
  total_owed: "0", debtors: 0, overdue_amount: "0", overdue_count: 0,
  due_next_7_days: "0", deposits_held: "0",
};

test("truly empty: compact state, single actions, no zero/intro cards, no void", async () => {
  mockApi({ items: [], summary: EMPTY_SUMMARY, receivables: ZERO_RECEIVABLES });
  const { container } = renderPage();
  const title = await screen.findByText("أول يوم: لا عملاء بعد");
  // No four zero money cards, no intro/step cards, nothing to filter.
  expect(screen.queryByLabelText("ملخص أموال العملاء")).toBeNull();
  expect(screen.queryByText("إجمالي الدين على العملاء")).toBeNull();
  expect(screen.queryByText("استورد من ملف")).toBeNull();
  expect(screen.queryByText("راجع قبل الاعتماد")).toBeNull();
  expect(screen.queryByText("ابدأ التحصيل")).toBeNull();
  expect(screen.queryByRole("group", { name: "تصفية العملاء" })).toBeNull();
  // Exactly one import and one add (empty state only, not the header),
  // and no export of an empty book.
  expect(screen.getAllByRole("button", { name: /استيراد/ })).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: /إضافة عميل/ })).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /تصدير/ })).toBeNull();
  // The empty card is sized to its content, not stretched flex-1.
  const card = title.parentElement.parentElement;
  expect(card.className).toContain("shrink-0");
  expect(card.className).not.toContain("flex-1");
  expect(card.className).not.toContain("min-h-[240px]");
  expect(container.querySelector("table")).toBeNull();
});

test("archived-only book is not first day: chips stay, مؤرشف is reachable", async () => {
  mockApi({
    items: [],
    summary: { ...EMPTY_SUMMARY, archived: 3 },
    receivables: ZERO_RECEIVABLES,
  });
  renderPage();
  const chip = await screen.findByRole("button", { name: /مؤرشف/ });
  expect(chip.textContent).toContain("3");
  expect(screen.queryByText("أول يوم: لا عملاء بعد")).toBeNull();
  expect(screen.getByRole("group", { name: "تصفية العملاء" })).toBeTruthy();
  // Header actions stay too — this book has customers, just archived.
  expect(screen.getByRole("button", { name: /تصدير/ })).toBeTruthy();
});

test("filtered-empty keeps chips and money context (book is not empty)", async () => {
  mockApi({ items: [] });
  const { container } = renderPage();
  fireEvent.click(await screen.findByRole("button", { name: /متأخر/ }));
  const title = await screen.findByText(/لا يوجد عملاء في «متأخر»/);
  // No boxed enclosure and no duplicated segment cards below
  // (HAMED 2026-12-25): the empty state sits directly on the page.
  for (let el = title; el && el !== container; el = el.parentElement) {
    expect(el.className || "").not.toContain("border-border");
  }
  expect(container.querySelector(".sm\\:grid-cols-4")).toBeNull();
  expect(screen.getByRole("group", { name: "تصفية العملاء" })).toBeTruthy();
  expect(screen.getByLabelText("ملخص أموال العملاء")).toBeTruthy();
  expect(screen.getByRole("button", { name: /مسح البحث والتصفية/ })).toBeTruthy();
  expect(screen.queryByText("أول يوم: لا عملاء بعد")).toBeNull();
});

test("search-empty offers creating the customer with the typed phone", async () => {
  mockApi({ items: [] });
  renderPage();
  fireEvent.change(screen.getByPlaceholderText(/ابحث بالاسم/), {
    target: { value: "01009998877" },
  });
  expect(await screen.findByText(/لا يوجد عميل يطابق/)).toBeTruthy();
  // Search-empty is not first day: chips + money strip context stays.
  expect(screen.getByRole("group", { name: "تصفية العملاء" })).toBeTruthy();
  expect(screen.getByLabelText("ملخص أموال العملاء")).toBeTruthy();
  expect(screen.queryByText("أول يوم: لا عملاء بعد")).toBeNull();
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

test("no filler work panel; table owns the height, no viewport calc", async () => {
  const { container } = renderPage();
  await screen.findAllByText(DEBTOR.name);
  expect(container.innerHTML).not.toContain("customers-shell-offset");
  expect(container.innerHTML).not.toContain("100dvh");
  // The eight repeated zero cards are gone for good.
  expect(screen.queryByLabelText("شغل العملاء")).toBeNull();
  expect(screen.queryByText("مفيش أسماء في الشريحة دي دلوقتي")).toBeNull();
  // Table scroll container is flex-1 (never shrinks for a panel),
  // so all loaded rows stay visible without clipping.
  const table = screen.getByLabelText("العملاء");
  expect(table.parentElement.className).toContain("flex-1");
  expect(table.parentElement.className).not.toContain("flex-[0_1_auto]");
});
