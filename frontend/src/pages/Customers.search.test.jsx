// @vitest-environment jsdom
/**
 * Customers search must ask the SERVER (GET /customers?search=), not filter
 * the first 150 loaded rows locally: a customer beyond the first page was
 * unfindable no matter what the owner typed.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock, apiCached: apiMock, peekCache: () => null }));
vi.mock("@/components/customers/CustomerDrawer", () => ({ default: () => null }));

const row = (id, name) => ({ id, name, phone: "0100", email: null, lifetime_value: "0", is_blocked: false, created_at: "2026-12-01T00:00:00Z" });

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path) => {
    const summary = { total: 999, active: 990, blocked: 9, vip: 3, has_phone: 500, total_lifetime_value: "123456", average_lifetime_value: "124", vip_threshold: "1000" };
    if (String(path).includes("search=")) {
      return Promise.resolve({ items: [row("c-999", "عميل بعيد")], next_cursor: null, summary });
    }
    return Promise.resolve({ items: [row("c-1", "عميل أول")], next_cursor: "cursor-1", summary });
  });
});

test("typing a search queries the server and shows its match", async () => {
  render(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
  await screen.findAllByText("عميل أول");
  fireEvent.change(screen.getByPlaceholderText(/ابحث بالاسم/), { target: { value: "بعيد" } });
  await waitFor(() => expect(apiMock.mock.calls.some(([p]) => String(p).includes("search="))).toBe(true));
  await screen.findAllByText("عميل بعيد");
  // The search request must carry the typed term, URL-encoded.
  const searchCall = apiMock.mock.calls.map(([p]) => String(p)).find((p) => p.includes("search="));
  expect(decodeURIComponent(searchCall)).toContain("search=بعيد");
  // B-04: segment + sort are server parameters, and the headline total is
  // the server summary (999), not the loaded page length. P1: the count
  // lives on the «جميع العملاء» segment itself — now the ds Tabs count
  // badge (bare number, no parentheses).
  expect(searchCall).toContain("segment=all");
  expect(searchCall).toContain("sort=ltv_desc");
  expect(screen.getByText("999")).toBeTruthy();
});
