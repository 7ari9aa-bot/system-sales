/**
 * A stale/duplicate SSE error must not kill the live connection or schedule
 * a second reconnect: the old handler closed whatever `source` pointed at
 * (the NEW stream after a reconnect) and overwrote the retry timer.
 * Failing-first (review team 1, 2026-12-08).
 */
import { describe, expect, it } from "vitest";
import { startNotificationPush } from "./realtimeNotifications";
import { startCommentPush } from "./realtimeComments";

function world(start, deps) {
  const w = { timers: [], sources: [] };
  const stop = start({
    ...deps,
    setTimer: (fn, ms) => { const t = { fn, ms, live: true }; w.timers.push(t); return t; },
    clearTimer: (t) => { t.live = false; },
    open: () => {
      const s = { onmessage: null, onerror: null, onopen: null, closed: false, close() { this.closed = true; } };
      w.sources.push(s);
      return s;
    },
  });
  w.stop = stop;
  w.live = () => w.timers.filter((t) => t.live);
  return w;
}

for (const [name, start, deps] of [
  ["notifications", startNotificationPush, { onEvent: async () => {} }],
  ["comments", startCommentPush, { reload: async () => {} }],
]) {
  describe(`${name} push reconnect guard`, () => {
    it("a duplicate error on the same stream schedules exactly one retry", () => {
      const w = world(start, deps);
      const first = w.sources[0];
      first.onerror();
      expect(() => first.onerror()).not.toThrow();
      expect(w.live()).toHaveLength(1);
      w.stop();
    });

    it("a stale error from the old stream does not close the new one", () => {
      const w = world(start, deps);
      const first = w.sources[0];
      first.onerror();
      const [retry] = w.live();
      retry.live = false;
      retry.fn(); // reconnect -> second source
      expect(w.sources).toHaveLength(2);
      const second = w.sources[1];
      first.onerror(); // stale frame from the dead stream
      expect(second.closed).toBe(false);
      expect(w.live()).toHaveLength(0);
      w.stop();
    });
  });
}
