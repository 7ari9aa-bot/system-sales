import { describe, expect, it, vi } from "vitest";
import { backoffMs, isNotificationFrame, startNotificationPush } from "@/lib/realtimeNotifications";

const frame = (over = {}) => JSON.stringify({
  stream: "notification.events",
  id: "1-0",
  payload: { notification_id: "n-1", ...over },
});

describe("which frames wake the bell", () => {
  it("accepts a frame on the notification stream", () => {
    expect(isNotificationFrame(frame())).toBe(true);
  });
  it("ignores other streams and broken frames", () => {
    expect(isNotificationFrame(JSON.stringify({ stream: "order.events", payload: {} }))).toBe(false);
    expect(isNotificationFrame(JSON.stringify({ stream: "social_comment.events", payload: {} }))).toBe(false);
    expect(isNotificationFrame("{not json")).toBe(false);
    expect(isNotificationFrame("")).toBe(false);
    expect(isNotificationFrame(undefined)).toBe(false);
    expect(isNotificationFrame("null")).toBe(false);
  });
});

describe("reconnect delay", () => {
  it("grows, then stops growing", () => {
    expect(backoffMs(0)).toBe(1000);
    expect(backoffMs(1)).toBe(2000);
    expect(backoffMs(2)).toBe(4000);
    expect(backoffMs(20)).toBe(30000);
  });
});

/** A hand-moved clock and a fake stream, so the push is tested with no browser. */
function world() {
  const w = { timers: [], source: null, opened: 0 };
  w.deps = {
    setTimer: (fn, ms) => { const t = { fn, ms, live: true }; w.timers.push(t); return t; },
    clearTimer: (t) => { t.live = false; },
    open: () => {
      w.opened += 1;
      w.source = { onmessage: null, onerror: null, onopen: null, closed: false, close() { this.closed = true; } };
      return w.source;
    },
  };
  w.fire = (t) => { t.live = false; return t.fn(); };
  w.live = () => w.timers.filter((t) => t.live);
  return w;
}

describe("the open dashboard learns of a notification as it is stored", () => {
  it("fires the reload for a notification frame", () => {
    const w = world();
    const onEvent = vi.fn();
    startNotificationPush({ onEvent, ...w.deps });
    w.source.onmessage({ data: frame() });
    w.fire(w.live().pop()); // the short settle window
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it("folds a burst into a single reload", () => {
    const w = world();
    const onEvent = vi.fn();
    startNotificationPush({ onEvent, ...w.deps });
    w.source.onmessage({ data: frame({ notification_id: "n-1" }) });
    w.source.onmessage({ data: frame({ notification_id: "n-2" }) });
    w.source.onmessage({ data: frame({ notification_id: "n-3" }) });
    w.live().forEach((t) => w.fire(t));
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it("does nothing for a frame that is not a notification", () => {
    const w = world();
    const onEvent = vi.fn();
    startNotificationPush({ onEvent, ...w.deps });
    w.source.onmessage({ data: JSON.stringify({ stream: "order.events", payload: {} }) });
    expect(w.live()).toHaveLength(0);
    expect(onEvent).not.toHaveBeenCalled();
  });

  it("reconnects after a drop, later each time, and starts over once it hears again", () => {
    const w = world();
    startNotificationPush({ onEvent: vi.fn(), ...w.deps });
    w.source.onerror();
    expect(w.source.closed).toBe(true);
    const first = w.live().pop();
    expect(first.ms).toBe(1000);
    w.fire(first);
    expect(w.opened).toBe(2);
    w.source.onerror();
    expect(w.live().pop().ms).toBe(2000);
    w.fire(w.live().pop());
    w.source.onopen();
    w.source.onerror();
    expect(w.live().pop().ms).toBe(1000);
  });

  it("stop() closes the stream and cancels everything pending", () => {
    const w = world();
    const onEvent = vi.fn();
    const stop = startNotificationPush({ onEvent, ...w.deps });
    w.source.onmessage({ data: frame() });
    stop();
    expect(w.source.closed).toBe(true);
    expect(w.live()).toHaveLength(0);
    w.source.onerror?.();
    expect(w.live()).toHaveLength(0);
    expect(onEvent).not.toHaveBeenCalled();
  });

  it("a failed reload is dropped, the screen keeps what it has", async () => {
    const w = world();
    const onEvent = vi.fn().mockRejectedValue(new Error("down"));
    startNotificationPush({ onEvent, ...w.deps });
    w.source.onmessage({ data: frame() });
    await expect(Promise.resolve(w.fire(w.live().pop()))).resolves.not.toThrow();
  });
});
