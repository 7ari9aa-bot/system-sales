// @vitest-environment jsdom
/**
 * The live bell: a notification that lands while the dashboard is open must
 * show up without a reload — badge, list, toast, and the channel's sound.
 * The stream is faked here (a handle the test drives); the reload, the diff,
 * the toast and the sound call are the real Header wiring.
 */
import React from "react";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor, within, renderHook, act } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Header from "./Header";
import { Toaster } from "@/components/ui/toaster";
import { useToast } from "@/components/ui/use-toast";

// The live-arrival test runs the real Header wiring end to end (stream frame
// → refetch → diff → toast + sound); on this box it takes ~5.4s, just over
// the repo's default 5000ms timeout. Same idiom as the other slow suites
// (vi.setConfig({ testTimeout: ... }) at the top of the file).
vi.setConfig({ testTimeout: 15000 });

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock, apiCached: apiMock }));

let streamHandle;
vi.mock("@/lib/notificationStream", () => ({
  NOTIFICATION_STREAM: "notification.events",
  openNotificationStream: () => {
    streamHandle = { onopen: null, onmessage: null, onerror: null, closed: false, close() { this.closed = true; } };
    return streamHandle;
  },
}));

const playForMock = vi.fn(() => true);
const repeatForMock = vi.fn();
const stopRepeatMock = vi.fn();
let soundStub;
vi.mock("@/hooks/useNotificationSounds", () => ({
  useNotificationSounds: () => soundStub,
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user: { full_name: "Luna", email: "luna@test.example" } }),
}));
vi.mock("@/components/dashboard/TokenIndicator", () => ({ default: () => null }));
vi.mock("@/components/dashboard/GlobalSearch", () => ({ default: () => null }));

const n1 = {
  id: "n-1", kind: "order_received", title: "New order #1001", title_ar: "طلب جديد #1001",
  body: "Order #1001 has been received.", body_ar: null, action_url: null,
  payload: { order_id: "o-1" }, read_at: null, created_at: "2026-12-07T10:00:00Z",
};
const n2 = {
  id: "n-2", kind: "low_stock", title: "Low stock alert", title_ar: "تنبيه انخفاض المخزون",
  body: "Variant X is at 2 (min: 5).", body_ar: null, action_url: null,
  payload: { variant_id: "v-1" }, read_at: null, created_at: "2026-12-07T10:05:00Z",
};

let listResponse;
let summaryResponse;
let digestResponse;

function summaryFor(rows) {
  const byKind = {};
  for (const row of rows) {
    byKind[row.kind] = byKind[row.kind] || { kind: row.kind, total: 0, unread: 0 };
    byKind[row.kind].total += 1;
    if (!row.read_at) byKind[row.kind].unread += 1;
  }
  return { total: rows.length, unread: rows.filter((r) => !r.read_at).length, by_kind: Object.values(byKind) };
}
function digestFor(rows) {
  const unread = rows.filter((r) => !r.read_at);
  const byKind = {};
  for (const row of unread) byKind[row.kind] = (byKind[row.kind] || 0) + 1;
  return {
    total_unread: unread.length,
    groups: Object.entries(byKind).map(([kind, count]) => ({ kind, count, latest_at: "2026-12-07T10:05:00Z" })),
  };
}

beforeEach(() => {
  // jsdom has no EventSource; the bell only subscribes when one exists.
  // A dummy class stands in for the browser's, the stream itself is faked.
  globalThis.EventSource = class { constructor() {} close() {} };
  listResponse = [n1];
  summaryResponse = summaryFor(listResponse);
  digestResponse = digestFor(listResponse);
  playForMock.mockClear();
  repeatForMock.mockClear();
  stopRepeatMock.mockClear();
  soundStub = {
    tones: [],
    prefs: { whatsapp: "whatsapp-bubble", messenger: "messenger-ding", instagram: "instagram-ping", enabled: true, repeatUrgent: false },
    loading: false,
    saving: false,
    error: "",
    quietNow: false,
    preview: vi.fn(),
    playFor: playForMock,
    saveSound: vi.fn(),
    repeatFor: repeatForMock,
    stopRepeat: stopRepeatMock,
    stopAllRepeats: vi.fn(),
    repeatPendingCount: () => 0,
  };
  apiMock.mockReset();
  apiMock.mockImplementation(async (path, opts) => {
    if (path === "/notifications?limit=50") return [...listResponse];
    if (path === "/notifications/unread-count") return { count: listResponse.filter((r) => !r.read_at).length };
    if (path === "/notifications/summary") return summaryResponse;
    if (path === "/notifications/digest") return digestResponse;
    if (path === "/notifications/n-2/read" && opts?.method === "PATCH") return { ...n2, read_at: "2026-12-07T10:06:00Z" };
    if (path === "/notifications/mark-all-read" && opts?.method === "POST") return { marked: 2 };
    return null;
  });
});

afterEach(() => {
  delete globalThis.EventSource;
  cleanup();
  // The toast store lives outside React: a toast from one test would still
  // be in the next test's DOM. Dismiss them all between tests.
  const { result, unmount } = renderHook(() => useToast());
  act(() => { result.current.dismiss(); });
  unmount();
});

const renderHeader = () =>
  render(
    <MemoryRouter>
      <I18nProvider>
        <Header onMenu={() => {}} />
        <Toaster />
      </I18nProvider>
    </MemoryRouter>,
  );

const frame = JSON.stringify({ stream: "notification.events", id: "9-0", payload: { notification_id: "n-2" } });

async function openBell() {
  const bell = await screen.findByRole("button", { name: /Notifications/ });
  fireEvent.pointerDown(bell);
  fireEvent.click(bell);
}

describe("the live bell", () => {
  test("a notification that lands while the dashboard is open updates the badge, the list, and toasts", async () => {
    renderHeader();
    await openBell();
    await screen.findByText("order");

    listResponse = [n2, n1];
    summaryResponse = summaryFor(listResponse);
    digestResponse = digestFor(listResponse);
    streamHandle.onmessage({ data: frame });

    // While the menu is open Radix hides the header with aria-hidden, so the
    // bell is only findable with hidden: true.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Notifications \(2\)/, hidden: true })).toBeTruthy(),
    );
    // The row is in the list AND the toast shows it: the owner sees it
    // twice, in two places. The toast title is one text node; the list
    // row's title is split by BidiText into per-word <bdi> runs.
    await waitFor(() => expect(screen.getByText("Low stock alert")).toBeTruthy());
    expect(within(screen.getByRole("menu")).getByText("stock")).toBeTruthy();
    expect(playForMock).toHaveBeenCalledWith(n2);
  });

  test("an urgent arrival starts the repeat, and reading it stops the repeat", async () => {
    soundStub.prefs = { ...soundStub.prefs, repeatUrgent: true };
    renderHeader();
    await openBell();
    await screen.findByText("order");

    listResponse = [n2, n1];
    summaryResponse = summaryFor(listResponse);
    digestResponse = digestFor(listResponse);
    streamHandle.onmessage({ data: frame });
    await waitFor(() => expect(repeatForMock).toHaveBeenCalledWith(n2));

    // The toast shows the same title: click the row inside the menu, not the toast.
    fireEvent.click(within(screen.getByRole("menu")).getByText("stock"));
    await waitFor(() => expect(stopRepeatMock).toHaveBeenCalledWith("n-2"));
    expect(apiMock).toHaveBeenCalledWith("/notifications/n-2/read", { method: "PATCH" });
  });

  test("the bell shows the latest five only, no filter tabs — filters live on the full page (P1)", async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({
      ...n1, id: `n-many-${i}`, title: `Notice ${i}`, title_ar: null, body: "", body_ar: null,
      read_at: "2026-12-08T10:00:00Z", created_at: `2026-12-08T1${i}:00:00Z`,
    }));
    listResponse = many;
    summaryResponse = summaryFor(listResponse);
    digestResponse = digestFor(listResponse);
    renderHeader();
    await openBell();
    const menu = await screen.findByRole("menu");
    await within(menu).findAllByText("Notice");
    // BidiText splits the digit out of the title, so assert on the
    // menu's whole text: five notices in, the sixth and seventh out.
    for (let i = 0; i < 5; i += 1) {
      expect(menu.textContent).toContain(`Notice ${i}`);
    }
    expect(menu.textContent).not.toContain("Notice 5");
    expect(menu.textContent).not.toContain("Notice 6");
    expect(screen.queryByTestId("notif-tab-all")).toBeNull();
    expect(screen.getByTestId("notif-view-all")).toBeTruthy();
  });

  test("a failed list never shows the server's internal error, and raw kinds read as words", async () => {
    // Live 2026-12-08: badge 4, list dead with "Failed to load notifications.
    // Check the notifications RLS policy or the notifications table schema."
    // and raw kind codes (pos.sale / pos.return / pos.shift) as words.
    const kinds = ["pos.sale", "pos.return", "pos.shift", "low_stock"];
    summaryResponse = {
      total: 4,
      unread: 4,
      by_kind: kinds.map((kind) => ({ kind, total: 1, unread: 1 })),
    };
    digestResponse = {
      total_unread: 4,
      groups: kinds.map((kind) => ({ kind, count: 1, latest_at: "2026-12-08T10:00:00Z" })),
    };
    apiMock.mockImplementation(async (path) => {
      if (path === "/notifications?limit=50") {
        throw new Error(
          "Failed to load notifications. Check the notifications RLS policy or the notifications table schema.",
        );
      }
      if (path === "/notifications/unread-count") return { count: 4 };
      if (path === "/notifications/summary") return summaryResponse;
      if (path === "/notifications/digest") return digestResponse;
      return null;
    });
    renderHeader();
    await openBell();

    const menu = await screen.findByRole("menu");
    await waitFor(() => expect(within(menu).getAllByText(/could not load/i).length).toBeGreaterThan(0));
    expect(menu.textContent).not.toMatch(/RLS|table schema|pos\.sale|pos\.return|pos\.shift/);
    expect(screen.getByRole("button", { name: /Notifications \(4\)/, hidden: true })).toBeTruthy();
  });
});
