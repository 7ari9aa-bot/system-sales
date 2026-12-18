/** Visual context protocol on the call socket, both directions. */
import { describe, expect, it, vi } from "vitest";

import {
  STREAM_STATE,
  parseVisualFocusFrame,
  startBrowserCall,
  visualContextFrame,
} from "./browserCall";

const SESSION = "11111111-1111-1111-1111-111111111111";
const tick = (ms = 5) => new Promise((resolve) => setTimeout(resolve, ms));

function fakeSocket() {
  const socket = {
    readyState: 1,
    sent: [],
    binaryType: "blob",
    send: vi.fn((chunk) => socket.sent.push(chunk)),
    close: vi.fn(() => {
      socket.readyState = 3;
    }),
    onmessage: null,
    onclose: null,
  };
  let handler = null;
  Object.defineProperty(socket, "onmessage", {
    get: () => handler,
    set: (fn) => {
      handler = fn;
      // The server's readiness word, as production sends it.
      queueMicrotask(() => handler?.({ data: JSON.stringify({ type: "call_ready" }) }));
    },
  });
  return socket;
}

const ticketOk = async () => ({
  ticket: "the-ticket",
  path: `/api/v1/voice/sessions/${SESSION}/stream`,
});

async function started({ sockets, ...options } = {}) {
  const call = await startBrowserCall({
    sessionId: SESSION,
    apiFn: vi.fn(ticketOk),
    wsFactory: async () => sockets.shift(),
    micFactory: () => ({ start: vi.fn(async () => {}), stop: vi.fn() }),
    playerFactory: () => ({ play: vi.fn(), stop: vi.fn() }),
    reconnectDelayMs: 0,
    ...options,
  });
  return call;
}

describe("parseVisualFocusFrame / visualContextFrame", () => {
  it("accepts only the one server shape", () => {
    expect(
      parseVisualFocusFrame(JSON.stringify({ type: "visual_focus", deck: "products", item_id: "p1" })),
    ).toEqual({ deck: "products", itemId: "p1" });
    expect(
      parseVisualFocusFrame(JSON.stringify({ type: "visual_focus", deck: "reports", item_id: null })),
    ).toEqual({ deck: "reports", itemId: null });
    expect(parseVisualFocusFrame(JSON.stringify({ type: "transcript", deck: "x" }))).toBeNull();
    expect(parseVisualFocusFrame(JSON.stringify({ type: "visual_focus" }))).toBeNull();
    expect(parseVisualFocusFrame("not json")).toBeNull();
    expect(parseVisualFocusFrame(new ArrayBuffer(2))).toBeNull();
  });

  it("frames the whole screen state, nulls to clear", () => {
    expect(
      JSON.parse(
        visualContextFrame({
          deck: "products",
          itemId: "p1",
          leftId: "p2",
          rightId: "p4",
          query: "كتان",
          count: 7,
          position: 3,
          state: "ready",
        }),
      ),
    ).toEqual({
      type: "visual_context",
      deck: "products",
      item_id: "p1",
      left_id: "p2",
      right_id: "p4",
      query: "كتان",
      count: 7,
      position: 3,
      state: "ready",
    });
    // An open deck with nothing focused is its own state, not a clear.
    expect(
      JSON.parse(visualContextFrame({ deck: "products", itemId: null, state: "empty", count: 0 })),
    ).toMatchObject({ deck: "products", item_id: null, state: "empty", count: 0 });
    expect(JSON.parse(visualContextFrame(null))).toEqual({
      type: "visual_context",
      deck: null,
      item_id: null,
      left_id: null,
      right_id: null,
      query: "",
      count: null,
      position: null,
      state: null,
    });
  });
});

describe("sendVisualContext on a live call", () => {
  it("sends the frame, and clearing sends nulls", async () => {
    const socket = fakeSocket();
    const call = await started({ sockets: [socket] });
    expect(call.state).toBe(STREAM_STATE.LIVE);

    call.sendVisualContext({ deck: "suppliers", itemId: "s9", leftId: "s8", count: 3, position: 2 });
    expect(JSON.parse(socket.sent.at(-1))).toMatchObject({
      type: "visual_context",
      deck: "suppliers",
      item_id: "s9",
      left_id: "s8",
      count: 3,
      position: 2,
    });

    call.sendVisualContext(null);
    expect(JSON.parse(socket.sent.at(-1))).toMatchObject({
      type: "visual_context",
      deck: null,
      item_id: null,
    });
  });

  it("resends the remembered context after a reconnect reopen", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    const call = await started({ sockets: [first, second] });
    call.sendVisualContext({ deck: "products", itemId: "p3" });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick();

    expect(call.state).toBe(STREAM_STATE.LIVE);
    expect(second.sent.map((frame) => JSON.parse(frame))).toContainEqual(
      expect.objectContaining({ type: "visual_context", deck: "products", item_id: "p3" }),
    );
  });

  it("context set while the socket is down is stored and sent on reopen", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    const call = await started({ sockets: [first, second] });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    call.sendVisualContext({ deck: "expenses", itemId: "e1" });
    await tick();

    expect(second.sent.map((frame) => JSON.parse(frame))).toContainEqual(
      expect.objectContaining({ type: "visual_context", deck: "expenses", item_id: "e1" }),
    );
  });

  it("a cleared context stays cleared across a reconnect — said again, never revived", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    const call = await started({ sockets: [first, second] });
    call.sendVisualContext({ deck: "products", itemId: "p1" });
    call.sendVisualContext(null);

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick();

    // The new socket hears the closed state explicitly; the old card
    // never comes back.
    const frames = second.sent.map((frame) => JSON.parse(frame));
    expect(frames).toEqual([
      expect.objectContaining({ type: "visual_context", deck: null, item_id: null }),
    ]);
  });

  it("server visual_focus frames reach onVisualFocusRequest, audio does not", async () => {
    const socket = fakeSocket();
    const onVisualFocusRequest = vi.fn();
    await started({ sockets: [socket], onVisualFocusRequest });

    socket.onmessage({
      data: JSON.stringify({ type: "visual_focus", deck: "reports", item_id: "sales_today" }),
    });
    expect(onVisualFocusRequest).toHaveBeenCalledWith({ deck: "reports", itemId: "sales_today" });

    socket.onmessage({ data: JSON.stringify({ type: "transcript", role: "user", text: "أهلاً" }) });
    expect(onVisualFocusRequest).toHaveBeenCalledTimes(1);
  });

  it("every return shape carries a no-op sendVisualContext", async () => {
    const noSession = await startBrowserCall({ sessionId: null });
    expect(typeof noSession.sendVisualContext).toBe("function");
    noSession.sendVisualContext({ deck: "products", itemId: "p1" });

    const refused = await startBrowserCall({
      sessionId: SESSION,
      apiFn: vi.fn(async () => {
        throw Object.assign(new Error("no"), { status: 409 });
      }),
    });
    expect(typeof refused.sendVisualContext).toBe("function");

    const micFailed = await startBrowserCall({
      sessionId: SESSION,
      apiFn: vi.fn(ticketOk),
      micFactory: () => ({
        start: vi.fn(async () => {
          throw Object.assign(new Error("mic_denied"), { code: "mic_denied" });
        }),
        stop: vi.fn(),
      }),
      playerFactory: () => ({ play: vi.fn(), stop: vi.fn() }),
    });
    expect(typeof micFailed.sendVisualContext).toBe("function");
  });
});
