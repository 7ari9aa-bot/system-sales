import { describe, expect, it, vi } from "vitest";
import { createRealtimeHub, hubUrl, SETTLE_MS } from "@/lib/realtimeHub";

function fakeWorld() {
  const made = [];
  const Source = function (url) { this.url = url; this.closed = false; made.push(this); };
  Source.prototype.close = function () { this.closed = true; };
  const timers = [];
  const setTimer = (fn, ms) => { const t = { fn, ms, cleared: false }; timers.push(t); return t; };
  const clearTimer = (t) => { if (t) t.cleared = true; };
  const runTimers = () => {
    for (const t of timers.splice(0)) if (!t.cleared) t.fn();
  };
  let minted = 0;
  const mint = vi.fn(async () => ({ stream_token: `tok${++minted}` }));
  let clock = 0;
  const hub = createRealtimeHub({
    mint, Source, base: "/api/v1", setTimer, clearTimer, now: () => clock,
  });
  const frame = (stream, id, payload = {}) => ({ data: JSON.stringify({ stream, id, payload }) });
  return { hub, made, mint, timers, runTimers, frame, advance: (ms) => { clock += ms; } };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe("the hub address", () => {
  it("subscribes to every client stream on one connection", () => {
    const url = hubUrl("/api/v1", "t k", null);
    for (const s of ["message.events", "conversation.events", "order.events",
      "notification.events", "pos_session.events", "social_comment.events"]) {
      expect(url).toContain(`streams=${encodeURIComponent(s)}`);
    }
    expect(url).toContain("token=t%20k");
    expect(url).not.toContain("cursor=");
  });

  it("resumes from the last frame id when reconnecting", () => {
    expect(hubUrl("/api/v1", "t", "123-4")).toContain("cursor=123-4");
  });
});

describe("the shared connection", () => {
  it("opens one EventSource for many subscribers and closes with the last", async () => {
    const w = fakeWorld();
    const unA = w.hub.subscribe(["message.events"], () => {});
    const unB = w.hub.subscribe(["order.events"], () => {});
    await tick();
    expect(w.made).toHaveLength(1);
    unA();
    expect(w.made[0].closed).toBe(false);
    unB();
    expect(w.made[0].closed).toBe(true);
  });

  it("opens nothing when the mint returns no token", async () => {
    const made = [];
    const Source = function (url) { this.url = url; made.push(this); };
    Source.prototype.close = function () {};
    const hub = createRealtimeHub({
      mint: async () => ({}),
      Source,
      base: "/api/v1",
      setTimer: () => ({}),
      clearTimer: () => {},
    });
    const un = hub.subscribe(["message.events"], () => {});
    await tick();
    expect(made).toHaveLength(0);
    un();
  });

  it("delivers a frame only to subscribers of its stream, after the settle window", async () => {
    const w = fakeWorld();
    const messages = [];
    const orders = [];
    w.hub.subscribe(["message.events"], (f) => messages.push(f));
    w.hub.subscribe(["order.events"], (f) => orders.push(f));
    await tick();
    w.made[0].onopen();
    w.made[0].onmessage(w.frame("message.events", "10-0", { conversation_id: "c1" }));
    expect(messages).toHaveLength(0); // coalescing, not yet delivered
    expect(w.timers.at(-1).ms).toBe(SETTLE_MS);
    w.runTimers();
    expect(messages).toHaveLength(1);
    expect(messages[0].payload.conversation_id).toBe("c1");
    expect(orders).toHaveLength(0);
  });

  it("coalesces a burst into one delivery carrying the latest frame", async () => {
    const w = fakeWorld();
    const got = [];
    w.hub.subscribe(["message.events"], (f) => got.push(f));
    await tick();
    w.made[0].onopen();
    for (let i = 0; i < 10; i += 1) w.made[0].onmessage(w.frame("message.events", `1${i}-0`));
    w.runTimers();
    expect(got).toHaveLength(1);
    expect(got[0].id).toBe("19-0");
  });

  it("floors deliveries at minIntervalMs with one trailing coalesce (PERF-03)", async () => {
    const w = fakeWorld();
    const got = [];
    w.hub.subscribe(["order.events"], (f) => got.push(f.id), { minIntervalMs: 5000 });
    await tick();
    w.made[0].onopen();
    w.made[0].onmessage(w.frame("order.events", "1-0"));
    expect(w.timers.at(-1).ms).toBe(SETTLE_MS); // first frame is not delayed
    w.runTimers();
    expect(got).toEqual(["1-0"]);
    // A continuous stream right after: one trailing delivery at the floor,
    // carrying the latest frame — not a refetch per event.
    w.advance(100);
    for (let i = 2; i <= 6; i += 1) w.made[0].onmessage(w.frame("order.events", `${i}-0`));
    expect(w.timers).toHaveLength(1);
    expect(w.timers[0].ms).toBe(4900);
    w.runTimers();
    expect(got).toEqual(["1-0", "6-0"]);
  });

  it("reconnects with a FRESH token and the last cursor, then asks subscribers to catch up", async () => {
    const w = fakeWorld();
    const reconnects = vi.fn();
    w.hub.subscribe(["message.events"], () => {}, { onReconnect: reconnects });
    await tick();
    w.made[0].onopen();
    expect(reconnects).not.toHaveBeenCalled(); // first connect is not a catch-up
    w.made[0].onmessage(w.frame("message.events", "42-1"));
    w.runTimers();
    w.made[0].onerror();
    expect(w.made[0].closed).toBe(true);
    w.runTimers(); // backoff timer fires -> mint + reopen
    await tick();
    expect(w.made).toHaveLength(2);
    expect(w.made[1].url).toContain("token=tok2");
    expect(w.made[1].url).toContain("cursor=42-1");
    w.made[1].onopen();
    expect(reconnects).toHaveBeenCalledTimes(1);
  });

  it("backs off when minting fails instead of hammering", async () => {
    const w = fakeWorld();
    w.mint.mockRejectedValueOnce(new Error("401"));
    w.hub.subscribe(["message.events"], () => {});
    await tick();
    expect(w.made).toHaveLength(0);
    expect(w.timers.at(-1).ms).toBe(1000);
    w.runTimers();
    await tick();
    expect(w.made).toHaveLength(1);
  });

  it("stays down when the gateway ends the stream with a reason", async () => {
    const w = fakeWorld();
    w.hub.subscribe(["message.events"], () => {});
    await tick();
    w.made[0].onopen();
    w.made[0].onmessage({ data: JSON.stringify({ error: { code: "tenant_suspended" } }) });
    expect(w.made[0].closed).toBe(true);
    w.runTimers();
    await tick();
    expect(w.made).toHaveLength(1); // no reconnect storm
  });

  it("ignores malformed frames and frames from a stale stream", async () => {
    const w = fakeWorld();
    const got = [];
    w.hub.subscribe(["message.events"], (f) => got.push(f));
    await tick();
    w.made[0].onopen();
    w.made[0].onmessage({ data: "not json" });
    w.made[0].onerror();
    w.runTimers();
    await tick();
    w.made[0].onmessage(w.frame("message.events", "99-0")); // stale
    w.runTimers();
    expect(got).toHaveLength(0);
  });
});
