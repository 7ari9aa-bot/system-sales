// @vitest-environment jsdom
/** Speed round 2: stat cards must never show fake zeros while the first
 * customers answer is still in flight — skeleton until loaded, and the
 * table shows skeleton rows, not a spinner under an empty table. */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock, apiCached: apiMock, peekCache: () => null }));
vi.mock("@/components/customers/CustomerDrawer", () => ({ default: () => null }));

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation(() => new Promise(() => {})); // pending forever
});

test("pending query: skeletons, no 0 / 0 ج.م stat values", () => {
  const { container } = render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
  expect(screen.getAllByLabelText("جارٍ تحميل إحصائيات العملاء")).toHaveLength(4);
  expect(container.textContent).not.toMatch(/0\s*ج\.م/);
  // No bare zero stat: the only digits allowed are in placeholders/labels.
  expect(screen.queryByText("0")).toBeNull();
  expect(container.querySelectorAll("tbody tr")).toHaveLength(10); // skeleton rows (min-10 table)
});
