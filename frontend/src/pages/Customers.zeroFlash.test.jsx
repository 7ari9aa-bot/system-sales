// @vitest-environment jsdom
/** Speed round 2 + P1 declutter: no stat cards any more — counts live on
 * the filter chips, and while the first customers answer is still in
 * flight the chips carry no counts at all (never a fake zero), and the
 * table shows skeleton rows, not a spinner under an empty table. */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock, apiCached: apiMock, peekCache: () => null }));
vi.mock("@/components/customers/CustomerDrawer", () => ({ default: () => null }));

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation(() => new Promise(() => {})); // pending forever
});

test("pending query: skeleton rows, no fake zero counts on the chips", () => {
  const { container } = render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
  expect(container.textContent).not.toMatch(/0\s*ج\.م/);
  expect(container.textContent).not.toContain("(0)");
  expect(screen.queryByText("إجمالي العملاء")).toBeNull(); // metric cards deleted (P1)
  expect(container.querySelectorAll("tbody tr")).toHaveLength(10); // skeleton rows (min-10 table)
});
