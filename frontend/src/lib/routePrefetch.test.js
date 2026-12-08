import { afterEach, describe, expect, it, vi } from "vitest";
import { connectionAllowsPrefetch, prefetchHandlers, prefetchRoute } from "./routePrefetch";

afterEach(() => vi.unstubAllGlobals());

describe("routePrefetch connection guard", () => {
  it("allows prefetch when the browser exposes no connection info", () => {
    vi.stubGlobal("navigator", {});
    expect(connectionAllowsPrefetch()).toBe(true);
  });

  it("never speculatively downloads on save-data or 2g", () => {
    vi.stubGlobal("navigator", { connection: { saveData: true, effectiveType: "4g" } });
    expect(connectionAllowsPrefetch()).toBe(false);
    vi.stubGlobal("navigator", { connection: { saveData: false, effectiveType: "2g" } });
    expect(connectionAllowsPrefetch()).toBe(false);
    vi.stubGlobal("navigator", { connection: { saveData: false, effectiveType: "slow-2g" } });
    expect(connectionAllowsPrefetch()).toBe(false);
    vi.stubGlobal("navigator", { connection: { saveData: false, effectiveType: "4g" } });
    expect(connectionAllowsPrefetch()).toBe(true);
  });

  it("is a no-op for unknown and settings routes", () => {
    vi.stubGlobal("navigator", {});
    expect(() => prefetchRoute("/settings/channels")).not.toThrow();
    expect(() => prefetchRoute("/nope")).not.toThrow();
    expect(() => prefetchRoute(null)).not.toThrow();
  });

  it("wires hover, focus and touchstart intent handlers", () => {
    const handlers = prefetchHandlers("/settings/channels");
    expect(Object.keys(handlers).sort()).toEqual(["onFocus", "onMouseEnter", "onTouchStart"]);
  });
});
