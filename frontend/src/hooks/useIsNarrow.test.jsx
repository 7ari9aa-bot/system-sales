// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useIsNarrow } from "./useIsNarrow";

const originalMatchMedia = window.matchMedia;
afterEach(() => {
  window.matchMedia = originalMatchMedia;
});

describe("useIsNarrow (extracted from Customers)", () => {
  it("reads the initial match synchronously and follows changes", () => {
    let listener;
    window.matchMedia = vi.fn((query) => ({
      matches: query.includes("639px"),
      media: query,
      addEventListener: (_event, fn) => { listener = fn; },
      removeEventListener: vi.fn(),
    }));
    const { result, unmount } = renderHook(() => useIsNarrow());
    expect(window.matchMedia).toHaveBeenCalledWith("(max-width: 639px)");
    expect(result.current).toBe(true);
    act(() => listener({ matches: false }));
    expect(result.current).toBe(false);
    unmount();
  });

  it("reads as not narrow when matchMedia is unavailable", () => {
    window.matchMedia = undefined;
    const { result } = renderHook(() => useIsNarrow());
    expect(result.current).toBe(false);
  });
});
