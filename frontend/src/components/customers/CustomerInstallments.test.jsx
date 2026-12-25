// @vitest-environment jsdom
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerInstallments from "./CustomerInstallments";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

const PLAN = {
  id: "p-1", customer_id: "c-1", total: "300.00", cadence: "monthly", note: null, cancelled: false,
  installments: [
    { id: "i-1", seq_no: 1, amount: "100.00", paid_amount: "100.00", remaining: "0.00", due_date: "2026-12-01", state: "paid" },
    { id: "i-2", seq_no: 2, amount: "100.00", paid_amount: "0.00", remaining: "100.00", due_date: "2026-12-20", state: "overdue" },
  ],
};

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts = {}) => {
    if (String(path).endsWith("/installments") && !opts.method) return Promise.resolve([PLAN]);
    if (String(path).includes("/remind")) {
      return Promise.resolve({ whatsapp_url: "https://wa.me/201001234567?text=x" });
    }
    return Promise.reject(new Error(`unexpected ${path}`));
  });
});

test("schedule shows paid + overdue and reminder is explicit", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => ({}));
  render(
    <I18nProvider forceLang="ar">
      <CustomerInstallments customerId="c-1" owesCents={20000} canManage canRemind reloadTick={0} />
    </I18nProvider>,
  );
  expect(await screen.findByText("متأخر")).toBeTruthy();
  expect(screen.getByText("مسدد")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /تذكير واتساب/ }));
  expect(await screen.findByText(/تم تسجيل التذكير/)).toBeTruthy();
  expect(open).toHaveBeenCalledWith(expect.stringContaining("wa.me"), "_blank", "noreferrer");
  open.mockRestore();
});

test("reminder refusal (no consent) is shown, nothing opens", async () => {
  apiMock.mockImplementation((path, opts = {}) => {
    if (String(path).endsWith("/installments") && !opts.method) return Promise.resolve([PLAN]);
    return Promise.reject(new Error("لا توجد موافقة مسجلة"));
  });
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  render(
    <I18nProvider forceLang="ar">
      <CustomerInstallments customerId="c-1" owesCents={20000} canManage canRemind reloadTick={0} />
    </I18nProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /تذكير واتساب/ }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(open).not.toHaveBeenCalled();
  open.mockRestore();
});

test("read-only (no customers:write): no reminder button to 403 on", async () => {
  render(
    <I18nProvider forceLang="ar">
      <CustomerInstallments customerId="c-1" owesCents={20000} canManage={false} canRemind={false} reloadTick={0} />
    </I18nProvider>,
  );
  expect(await screen.findByText("متأخر")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /تذكير واتساب/ })).toBeNull();
});

test("blocked popup: no fake success — honest error plus the link", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  render(
    <I18nProvider forceLang="ar">
      <CustomerInstallments customerId="c-1" owesCents={20000} canManage canRemind reloadTick={0} />
    </I18nProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /تذكير واتساب/ }));
  expect(await screen.findByText(/منع فتح واتساب/)).toBeTruthy();
  expect(screen.queryByText(/تم تسجيل التذكير وفتح واتساب/)).toBeNull();
  expect(screen.getByRole("link", { name: /فتح واتساب بالرسالة الجاهزة/ })).toBeTruthy();
  open.mockRestore();
});
