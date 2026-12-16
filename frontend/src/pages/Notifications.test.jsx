// @vitest-environment jsdom
/**
 * Full notifications page: real API list/summary, state+kind filters in
 * the URL, mark-one / mark-all, settings link separate, profile tile and
 * bell entry point here (not settings).
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Notifications, { notificationGroup, groupDuplicateNotifications } from "./Notifications";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock, apiCached: apiMock, peekCache: () => null }));

const now = new Date();
const iso = (daysAgo) => new Date(now.getTime() - daysAgo * 86_400_000).toISOString();
const rows = [
  { id: "n-1", kind: "order_received", title: "New order", title_ar: "طلب جديد #12", body: "x", body_ar: "من عميل", action_url: "/inbox", payload: {}, read_at: null, created_at: iso(0) },
  { id: "n-2", kind: "low_stock", title: "Low", title_ar: "مخزون قليل", body: "y", body_ar: "هودي", action_url: null, payload: {}, read_at: iso(0), created_at: iso(1) },
];

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/notifications/summary") {
      return Promise.resolve({ total: 2, unread: 1, by_kind: [
        { kind: "order_received", total: 1, unread: 1 },
        { kind: "low_stock", total: 1, unread: 0 },
      ] });
    }
    if (p.includes("/read") && opts?.method === "PATCH") {
      return Promise.resolve({ ...rows[0], read_at: iso(0) });
    }
    if (p === "/notifications/mark-all-read") return Promise.resolve({ marked: 1 });
    if (p.startsWith("/notifications?")) {
      if (p.includes("unread_only=true")) return Promise.resolve([rows[0]]);
      if (p.includes("kind=low_stock")) return Promise.resolve([rows[1]]);
      return Promise.resolve(rows);
    }
    return Promise.resolve({});
  });
});

function renderPage(entry = "/notifications") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider forceLang="ar">
        <Notifications />
      </I18nProvider>
    </MemoryRouter>,
  );
}

test("groups by day, filters hit the server, settings link is separate", async () => {
  renderPage();
  await screen.findByText("طلب جديد #12");
  expect(screen.getByText("اليوم")).toBeTruthy();
  expect(screen.getAllByText("أمس").length).toBeGreaterThan(0);
  expect(screen.getByText("إعدادات الإشعارات والأصوات").closest("a")?.getAttribute("href"))
    .toBe("/settings/notifications");

  fireEvent.click(screen.getByTestId("notif-state-unread"));
  await waitFor(() => expect(apiMock.mock.calls.some(
    ([p]) => String(p).includes("unread_only=true"))).toBe(true));

  fireEvent.click(screen.getByTestId("notif-kind-low_stock"));
  await waitFor(() => expect(apiMock.mock.calls.some(
    ([p]) => String(p).includes("kind=low_stock"))).toBe(true));
});

test("mark one and mark all call the real endpoints", async () => {
  renderPage();
  await screen.findByText("طلب جديد #12");
  fireEvent.click(screen.getByLabelText("تعليم كمقروء"));
  await waitFor(() => expect(apiMock.mock.calls.some(
    ([p, o]) => String(p) === "/notifications/n-1/read" && o?.method === "PATCH")).toBe(true));

  fireEvent.click(screen.getByText("تعليم الكل كمقروء"));
  await waitFor(() => expect(apiMock.mock.calls.some(
    ([p]) => String(p) === "/notifications/mark-all-read")).toBe(true));
});

test("empty filtered state offers show-all, never a generic void", async () => {
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p === "/notifications/summary") return Promise.resolve({ total: 0, unread: 0, by_kind: [] });
    return Promise.resolve([]);
  });
  renderPage("/notifications?state=unread");
  await screen.findByText("لا توجد إشعارات مطابقة");
  expect(screen.getByText("عرض الكل")).toBeTruthy();
});

test("notificationGroup calendar boundaries", () => {
  const noon = new Date(2026, 11, 9, 12, 0, 0);
  expect(notificationGroup(new Date(2026, 11, 9, 1).toISOString(), noon)).toBe("today");
  expect(notificationGroup(new Date(2026, 11, 8, 23).toISOString(), noon)).toBe("yesterday");
  expect(notificationGroup(new Date(2026, 11, 4, 12).toISOString(), noon)).toBe("week");
  expect(notificationGroup(new Date(2026, 10, 20, 12).toISOString(), noon)).toBe("older");
});

test("groupDuplicateNotifications collapses exact duplicates with count and ids", () => {
  const rows = [
    { id: 1, kind: "low_stock", title_ar: "مخزون قليل", body_ar: "قميص", action_url: "/x", read_at: "2026-12-09T00:00:00Z" },
    { id: 2, kind: "low_stock", title_ar: "مخزون قليل", body_ar: "قميص", action_url: "/x", read_at: null },
    { id: 3, kind: "low_stock", title_ar: "مخزون قليل", body_ar: "بنطلون", action_url: "/x", read_at: null },
  ];
  const grouped = groupDuplicateNotifications(rows);
  expect(grouped).toHaveLength(2);
  expect(grouped[0].count).toBe(2);
  expect(grouped[0].ids).toEqual([1, 2]);
  expect(grouped[0].unread).toBe(true);
  expect(grouped[1].count).toBe(1);
});
