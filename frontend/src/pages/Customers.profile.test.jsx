// @vitest-environment jsdom
/**
 * The customer profile IS the customer account (HAMED, 2026-12-23):
 * clicking a customer's NAME in /customers opens their record (which
 * opens on دين/عربون), and there is no separate account button up top.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock, apiCached: apiMock, peekCache: () => null }));
vi.mock("@/hooks/useNotificationSounds", () => ({
  useNotificationSounds: () => ({ playFor: vi.fn() }),
}));
vi.mock("@/components/customers/CustomerDrawer", () => ({
  default: ({ customer }) =>
    customer ? <div role="dialog" aria-label="سجل العميل">{customer.name}</div> : null,
}));

const CUSTOMER = {
  id: "c-1", name: "أحمد سمير", phone: "01001234567", email: null,
  lifetime_value: "0", is_blocked: false, created_at: "2026-12-01T00:00:00Z",
};

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockResolvedValue({
    items: [CUSTOMER],
    next_cursor: null,
    summary: {
      total: 1, active: 1, blocked: 0, vip: 0, has_phone: 1,
      total_lifetime_value: "0", average_lifetime_value: "0",
    },
  });
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/customers"]}>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
}

test("clicking the customer's name opens their profile", async () => {
  renderPage();
  // Mobile card + desktop table both carry the name as the entry.
  const nameButtons = await screen.findAllByRole("button", { name: "فتح سجل أحمد سمير" });
  expect(nameButtons.length).toBeGreaterThan(0);
  expect(screen.queryByRole("dialog")).toBeNull();

  fireEvent.click(nameButtons[nameButtons.length - 1]);
  const dialog = await screen.findByRole("dialog", { name: "سجل العميل" });
  expect(dialog.textContent).toContain("أحمد سمير");
});

test("the name entry is a real focusable button (keyboard accessible)", async () => {
  renderPage();
  const [nameButton] = await screen.findAllByRole("button", { name: "فتح سجل أحمد سمير" });
  expect(nameButton.tagName).toBe("BUTTON");
  nameButton.focus();
  expect(document.activeElement).toBe(nameButton);
});

test("no separate customer-account button above the list", async () => {
  renderPage();
  await screen.findAllByRole("button", { name: "فتح سجل أحمد سمير" });
  expect(screen.queryByRole("link", { name: /حساب العميل/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /حساب العميل \(دين\/عربون\)/ })).toBeNull();
  expect(document.querySelector('a[href="/customers/account"]')).toBeNull();
});
