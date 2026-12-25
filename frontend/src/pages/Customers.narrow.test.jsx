// @vitest-environment jsdom
/** Perf majors: at 360px only the mobile list DOM exists — the hidden
 * 1180px desktop table must not render alongside it (double DOM). */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Customers from "./Customers";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock, apiCached: apiMock, peekCache: () => null }));
vi.mock("@/hooks/useNotificationSounds", () => ({
  useNotificationSounds: () => ({ playFor: vi.fn() }),
}));
vi.mock("@/components/customers/CustomerDrawer", () => ({ default: () => null }));

const originalMatchMedia = window.matchMedia;
beforeEach(() => {
  cleanup();
  window.matchMedia = (query) => ({
    matches: query.includes("1023px"),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  apiMock.mockReset();
  apiMock.mockResolvedValue({
    items: [{
      id: "c-1", name: "أحمد سمير", phone: "01001234567",
      lifetime_value: "0", is_blocked: false, created_at: "2026-12-01T00:00:00Z",
    }],
    next_cursor: null,
    summary: { total: 1, active: 1, blocked: 0, vip: 0, has_phone: 1, total_lifetime_value: "0", average_lifetime_value: "0" },
  });
});
afterEach(() => { window.matchMedia = originalMatchMedia; });

test("narrow viewport renders one list DOM, no desktop table", async () => {
  const { container } = render(
    <MemoryRouter initialEntries={["/customers"]}>
      <I18nProvider forceLang="ar">
        <Customers />
      </I18nProvider>
    </MemoryRouter>,
  );
  const nameButtons = await screen.findAllByRole("button", { name: "فتح سجل أحمد سمير" });
  expect(nameButtons).toHaveLength(1);
  expect(container.querySelector("table")).toBeNull();
  // First page is 50 rows, not 150.
  expect(apiMock.mock.calls.some(([path]) => String(path).includes("limit=50"))).toBe(true);
});
