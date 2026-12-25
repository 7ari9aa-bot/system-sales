import { describe, expect, it, vi } from "vitest";
import { MONEY_CACHE_PREFIXES, startRealtimeInvalidation } from "@/lib/realtimeInvalidation";

function fakeWorld() {
  const subs = [];
  const subscribe = vi.fn((streams, onEvent, options) => {
    const sub = { streams, onEvent, options };
    subs.push(sub);
    return () => { sub.stopped = true; };
  });
  const queryClient = { invalidateQueries: vi.fn() };
  const clearCache = vi.fn();
  const stop = startRealtimeInvalidation({ subscribe, queryClient, clearCache });
  return { subs, queryClient, clearCache, stop };
}

describe("realtime cache invalidation", () => {
  it("a money event clears only money-derived caches, at a floored rate", () => {
    const w = fakeWorld();
    const money = w.subs.find((s) => s.streams.includes("order.events"));
    expect(money.streams).toContain("pos_session.events");
    expect(money.options.minIntervalMs).toBeGreaterThanOrEqual(1000);
    money.onEvent({ stream: "order.events" });
    expect(w.clearCache).toHaveBeenCalledWith(MONEY_CACHE_PREFIXES);
    expect(MONEY_CACHE_PREFIXES).toContain("/analytics");
    expect(MONEY_CACHE_PREFIXES).not.toContain("/ai/agents");
    const arg = w.queryClient.invalidateQueries.mock.calls[0][0];
    expect(arg.predicate({ queryKey: ["orders"] })).toBe(true);
    expect(arg.predicate({ queryKey: ["sales-chat", "threads"] })).toBe(false);
    expect(arg.predicate({ queryKey: ["facebook", "activity"] })).toBe(false);
  });

  it("a message only drops analytics keys, never the whole cache", () => {
    const w = fakeWorld();
    const conv = w.subs.find((s) => s.streams.includes("message.events"));
    conv.onEvent({ stream: "message.events" });
    expect(w.clearCache).toHaveBeenCalledWith("/analytics");
    expect(w.queryClient.invalidateQueries).not.toHaveBeenCalled();
  });

  it("invalidates before re-reads run (priority) and catches up on reconnect", () => {
    const w = fakeWorld();
    for (const sub of w.subs) expect(sub.options.priority).toBe(-1);
    const money = w.subs.find((s) => s.streams.includes("order.events"));
    money.options.onReconnect();
    expect(w.queryClient.invalidateQueries).toHaveBeenCalledTimes(1);
  });

  it("stop unsubscribes both", () => {
    const w = fakeWorld();
    w.stop();
    expect(w.subs.every((s) => s.stopped)).toBe(true);
  });
});
