import { afterEach, describe, expect, it, vi } from "vitest";
import {
  connectionAllowsIdlePrefetch,
  connectionAllowsPrefetch,
  prefetchHandlers,
  prefetchRoute,
} from "./routePrefetch";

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

  it("is a no-op for unknown routes; settings routes warm their closure", () => {
    vi.stubGlobal("navigator", {});
    // Settings intent prefetch (loading-review2): layout + page chunk.
    expect(() => prefetchRoute("/settings/channels")).not.toThrow();
    expect(() => prefetchRoute("/settings")).not.toThrow();
    expect(() => prefetchRoute("/settings/agents")).not.toThrow();
    expect(() => prefetchRoute("/nope")).not.toThrow();
    expect(() => prefetchRoute(null)).not.toThrow();
  });

  it("idle speculation is stricter than intent: explicit 4g only", () => {
    vi.stubGlobal("navigator", {});
    expect(connectionAllowsIdlePrefetch()).toBe(false);
    vi.stubGlobal("navigator", { connection: { saveData: false, effectiveType: "3g" } });
    expect(connectionAllowsIdlePrefetch()).toBe(false);
    expect(connectionAllowsPrefetch()).toBe(true);
    vi.stubGlobal("navigator", { connection: { saveData: true, effectiveType: "4g" } });
    expect(connectionAllowsIdlePrefetch()).toBe(false);
    vi.stubGlobal("navigator", { connection: { saveData: false, effectiveType: "4g" } });
    expect(connectionAllowsIdlePrefetch()).toBe(true);
  });

  it("wires hover, focus and touchstart intent handlers", () => {
    const handlers = prefetchHandlers("/settings/channels");
    expect(Object.keys(handlers).sort()).toEqual(["onFocus", "onMouseEnter", "onTouchStart"]);
  });
});
