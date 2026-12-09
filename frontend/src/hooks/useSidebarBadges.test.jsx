// @vitest-environment jsdom
/**
 * Loading-review2: sidebar badges froze at first paint and kept the
 * previous app's counts after an app switch. They must refresh on
 * scope change, focus, interval and cache revalidation.
 */
import React from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const apiCached = vi.fn();
const peekCache = vi.fn(() => null);
let scope = { workspaceId: "ws-a", locationId: null };
let subscriber = null;

vi.mock("@/lib/api", () => ({
  apiCached: (...args) => apiCached(...args),
  peekCache: (...args) => peekCache(...args),
  getWorkspaceScope: () => scope,
  subscribeCache: (_path, cb) => {
    subscriber = cb;
    return () => {
      subscriber = null;
    };
  },
}));

import useSidebarBadges, { BADGES_REFRESH_MS } from "./useSidebarBadges";

const dash = (unread, low, out) => ({
  conversations: { unread },
  low_stock_count: low,
  out_of_stock_count: out,
});

const wrapper = ({ children }) => <MemoryRouter>{children}</MemoryRouter>;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  scope = { workspaceId: "ws-a", locationId: null };
  apiCached.mockReset().mockResolvedValue(dash(3, 2, 1));
  peekCache.mockReset().mockReturnValue(null);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("useSidebarBadges refresh", () => {
  it("loads, then refreshes on interval and focus", async () => {
    const { result } = renderHook(() => useSidebarBadges(), { wrapper });
    await act(async () => {
      vi.advanceTimersByTime(700);
    });
    await waitFor(() => expect(result.current.unread).toBe(3));
    expect(result.current.stockIssues).toBe(3);
    const callsAfterLoad = apiCached.mock.calls.length;

    apiCached.mockResolvedValue(dash(9, 0, 0));
    await act(async () => {
      vi.advanceTimersByTime(BADGES_REFRESH_MS);
    });
    await waitFor(() => expect(result.current.unread).toBe(9));
    expect(apiCached.mock.calls.length).toBeGreaterThan(callsAfterLoad);

    apiCached.mockResolvedValue(dash(12, 1, 1));
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(result.current.unread).toBe(12));
  });

  it("scope change resets then re-reads under the new app", async () => {
    const { result } = renderHook(() => useSidebarBadges(), { wrapper });
    await act(async () => {
      vi.advanceTimersByTime(700);
    });
    await waitFor(() => expect(result.current.unread).toBe(3));

    scope = { workspaceId: "ws-b", locationId: null };
    apiCached.mockResolvedValue(dash(7, 5, 5));
    await act(async () => {
      window.dispatchEvent(new CustomEvent("fihrist:scope-changed"));
    });
    await waitFor(() => expect(result.current.unread).toBe(7));
    expect(result.current.stockIssues).toBe(10);
  });

  it("cache revalidation landing behind the paint updates badges", async () => {
    const { result } = renderHook(() => useSidebarBadges(), { wrapper });
    await act(async () => {
      vi.advanceTimersByTime(700);
    });
    await waitFor(() => expect(result.current.unread).toBe(3));
    await act(async () => {
      subscriber(dash(20, 4, 2));
    });
    expect(result.current.unread).toBe(20);
    expect(result.current.stockIssues).toBe(6);
  });
});
