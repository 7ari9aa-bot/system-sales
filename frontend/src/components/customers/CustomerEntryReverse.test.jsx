// @vitest-environment jsdom
/**
 * عكس قيد حساب العميل: the confirm names the customer, the amount and
 * the resulting balance, a reason is required, and the reversal posts to
 * the ledger endpoint that always existed.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerEntryReverse from "./CustomerEntryReverse";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

const ENTRY = { id: "e-2", entry_type: "payment", amount: "-50.00", reverses_entry_id: null };

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockResolvedValue({ id: "e-3", entry_type: "reversal", amount: "50.00" });
});

function draw(onDone = vi.fn()) {
  render(
    <I18nProvider forceLang="ar">
      <CustomerEntryReverse entry={ENTRY} customerName="أحمد سمير" balanceCents={25000} onDone={onDone} />
    </I18nProvider>,
  );
  return onDone;
}

test("confirm names customer, amount and resulting balance; reason required; posts reversal", async () => {
  const onDone = draw();
  fireEvent.click(screen.getByRole("button", { name: "عكس القيد" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).toContain("أحمد سمير");
  expect(dialog.textContent).toContain("50");
  // 250.00 owed, reversing a -50 payment makes it 300.00 owed.
  expect(dialog.textContent).toContain("300");

  fireEvent.click(screen.getByRole("button", { name: "تأكيد عكس القيد" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(apiMock).not.toHaveBeenCalled();

  fireEvent.change(screen.getByPlaceholderText(/سُجّل السداد مرتين/), {
    target: { value: "سُجّل مرتين" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تأكيد عكس القيد" }));
  await waitFor(() => expect(onDone).toHaveBeenCalled());
  expect(apiMock).toHaveBeenCalledWith(
    "/customer-accounts/entries/e-2/reverse",
    expect.objectContaining({
      method: "POST",
      body: { reason: "سُجّل مرتين" },
      headers: { "Idempotency-Key": expect.stringContaining("entry-reverse-") },
    }),
  );
});
