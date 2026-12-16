import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import React from "react";
import { STREAM_STATE } from "../../voice/browserCall";
import { I18nProvider } from "@/lib/i18n";
import { closeReasonFor, createCallController } from "./callControl";

function harness({ sessionId = "sess-1", state = STREAM_STATE.LIVE, message = "" } = {}) {
  const stop = vi.fn();
  const openSession = vi.fn(async () => sessionId);
  const startCall = vi.fn(async ({ onState }) => {
    onState(state, message);
    return { stop, state };
  });
  const changes = [];
  const ended = vi.fn();
  const endSession = vi.fn(async () => true);
  const controller = createCallController({
    openSession,
    startCall,
    endSession,
    onChange: (payload) => changes.push(payload),
    onEnd: ended,
  });
  return { controller, openSession, startCall, stop, changes, ended, endSession };
}

describe("callControl", () => {
  it("opens one session, starts one call, and stops it on the second press", async () => {
    const h = harness();

    await h.controller.toggle();
    expect(h.openSession).toHaveBeenCalledTimes(1);
    expect(h.startCall.mock.calls[0][0].sessionId).toBe("sess-1");
    expect(h.controller.calling).toBe(true);

    await h.controller.toggle();
    expect(h.stop).toHaveBeenCalledTimes(1);
    expect(h.controller.calling).toBe(false);
    expect(h.ended).toHaveBeenCalledTimes(1);
  });

  it("flushes the visual screen state — including an explicit closed — when the handle lands", async () => {
    const sendVisualContext = vi.fn();
    const controller = createCallController({
      openSession: vi.fn(async () => "sess-1"),
      startCall: vi.fn(async ({ onState }) => {
        onState(STREAM_STATE.LIVE, "");
        return { stop: vi.fn(), state: STREAM_STATE.LIVE, sendVisualContext };
      }),
    });
    // Said before the call exists: «مفيش كروت معروضة» must still reach
    // the fresh call, not be swallowed as "nothing to send".
    controller.sendVisualContext(null);
    await controller.toggle();
    expect(sendVisualContext).toHaveBeenCalledWith(null);

    controller.sendVisualContext({ deck: "products", itemId: "p1" });
    expect(sendVisualContext).toHaveBeenLastCalledWith({ deck: "products", itemId: "p1" });
  });

  it("surfaces a refusal and never reports the call as live", async () => {
    const h = harness({ state: STREAM_STATE.REFUSED, message: "هذه الجلسة لا تدعم الصوت المباشر حالياً." });

    await h.controller.toggle();

    expect(h.controller.calling).toBe(false);
    expect(h.changes.at(-1)).toEqual({
      calling: false,
      error: "هذه الجلسة لا تدعم الصوت المباشر حالياً.",
      state: STREAM_STATE.REFUSED,
    });
    expect(h.stop).toHaveBeenCalledTimes(1);
  });

  it("does not show an error when the call ends normally", async () => {
    const h = harness({ state: STREAM_STATE.CLOSED, message: "المكالمة اتقفلت." });

    await h.controller.toggle();

    expect(h.changes.at(-1)).toEqual({ calling: false, error: null, state: STREAM_STATE.CLOSED });
  });

  it("reports a failure to start instead of staying stuck on calling", async () => {
    const openSession = vi.fn(async () => {
      throw new Error("offline");
    });
    const changes = [];
    const controller = createCallController({
      openSession,
      startCall: vi.fn(),
      onChange: (payload) => changes.push(payload),
    });

    await controller.toggle();

    expect(controller.calling).toBe(false);
    expect(changes.at(-1).error).toBeTruthy();
  });
});

describe("the composer shows the call button", () => {
  it("renders a real call control beside dictation", async () => {
    const Composer = (await import("./Composer")).default;
    const VoiceProvider = (await import("@/voice/VoiceProvider")).default;
    const html = renderToStaticMarkup(
      React.createElement(
        I18nProvider,
        null,
        React.createElement(
          VoiceProvider,
          null,
          React.createElement(Composer, { value: "", onChange() {}, onSend() {}, disabled: false, error: null }),
        ),
      ),
    );

    expect(html).toContain('data-testid="assistant-call"');
    // The provider chain (VoiceScreen, orb, floating pill) is a heavy import on
    // this small box; the 5s default is not enough to load it.
  }, 30_000);

  it("interrupt silences the call without ending it", async () => {
    const handle = { stop: vi.fn(), interrupt: vi.fn(), state: STREAM_STATE.LIVE };
    const controller = createCallController({
      openSession: async () => "s-1",
      startCall: async () => handle,
    });

    await controller.toggle();
    expect(controller.interrupt()).toBe(true);

    expect(handle.interrupt).toHaveBeenCalledTimes(1);
    // المقاطعة مش إنهاء: المكالمة لسه يعملة والزر لسه في وضع "شغّال".
    expect(handle.stop).not.toHaveBeenCalled();
    expect(controller.calling).toBe(true);
  });

  it("interrupt before a call does nothing and says so", () => {
    const controller = createCallController({
      openSession: async () => "s-1",
      startCall: async () => ({ stop: vi.fn(), state: STREAM_STATE.LIVE }),
    });

    expect(controller.interrupt()).toBe(false);
  });


  it("stale session is dropped once and a fresh call opens instead of showing 404", async () => {
    const openSession = vi.fn(async () => `s-${openSession.mock.calls.length}`);
    const startCall = vi
      .fn()
      .mockImplementationOnce(async () => ({ state: STREAM_STATE.NOT_FOUND, stop: vi.fn() }))
      .mockImplementationOnce(async ({ onState }) => {
        onState(STREAM_STATE.LIVE);
        return { state: STREAM_STATE.LIVE, stop: vi.fn(), interrupt: vi.fn() };
      });
    const resetSession = vi.fn(async () => {});
    const controller = createCallController({ openSession, startCall, resetSession });

    await controller.toggle();

    expect(resetSession).toHaveBeenCalledTimes(1);
    expect(openSession).toHaveBeenCalledTimes(2);
    expect(startCall).toHaveBeenCalledTimes(2);
    expect(startCall.mock.calls[1][0].sessionId).toBe("s-2");
    expect(controller.calling).toBe(true);
  });

  it("does not retry forever when the fresh session is refused too", async () => {
    const openSession = vi.fn(async () => "s-1");
    const startCall = vi.fn(async () => ({ state: STREAM_STATE.NOT_FOUND, stop: vi.fn() }));
    const resetSession = vi.fn(async () => {});
    const controller = createCallController({ openSession, startCall, resetSession });

    await controller.toggle();

    expect(openSession).toHaveBeenCalledTimes(2);
    expect(controller.calling).toBe(false);
  });
});

describe("callControl and the real audio", () => {
  it("passes the microphone gesture and the audio count through to the screen", async () => {
    const stop = vi.fn();
    const resumeMic = vi.fn(async () => true);
    const openSession = vi.fn(async () => "sess-1");
    const startCall = vi.fn(async ({ onState }) => {
      onState(STREAM_STATE.LIVE, "");
      return { stop, resumeMic, state: STREAM_STATE.LIVE, audio: { frames: 3, bytes: 1440 } };
    });
    const controller = createCallController({ openSession, startCall });

    // Before any call there is nothing to resume and nothing heard.
    expect(await controller.resumeMic()).toBe(false);
    expect(controller.audio).toEqual({ frames: 0, bytes: 0 });

    await controller.toggle();

    expect(controller.audio).toEqual({ frames: 3, bytes: 1440 });
    expect(await controller.resumeMic()).toBe(true);
    expect(resumeMic).toHaveBeenCalledTimes(1);
  });

  it("does not carry a failure onto the next successful call", async () => {
    // مرة فشلت المحاولة، ومرة نجحت: رسالة الفشل مش من حقها تفضل على الشاشة.
    let attempt = 0;
    const stop = vi.fn();
    const changes = [];
    const controller = createCallController({
      openSession: async () => "sess-1",
      startCall: async ({ onState }) => {
        attempt += 1;
        if (attempt === 1) throw new Error("network down");
        onState(STREAM_STATE.LIVE, "");
        return { stop, state: STREAM_STATE.LIVE };
      },
      onChange: (payload) => changes.push(payload),
    });

    await controller.toggle();
    expect(changes.at(-1).error).toBeTruthy();

    await controller.toggle();
    expect(changes.at(-1).error).toBeNull();
    expect(changes.at(-1).calling).toBe(true);
  });

  it("ignores a late state from the call that already ended", async () => {
    // المحاولة القديمة بتبلّغ CLOSED بعد ما التانية بدأت: شاشة فشل حمرا طول الاتصال.
    const stop = vi.fn();
    const stale = [];
    let attempt = 0;
    const changes = [];
    const controller = createCallController({
      openSession: async () => "sess-1",
      startCall: async ({ onState }) => {
        attempt += 1;
        if (attempt === 1) {
          stale.push(onState);
          throw new Error("first attempt failed");
        }
        onState(STREAM_STATE.LIVE, "");
        return { stop, state: STREAM_STATE.LIVE };
      },
      onChange: (payload) => changes.push(payload),
    });

    await controller.toggle();
    await controller.toggle();
    stale[0](STREAM_STATE.CLOSED, "الخدمة غير متاحة");

    expect(changes.at(-1).error).toBeNull();
    expect(changes.at(-1).state).toBe(STREAM_STATE.LIVE);
    expect(controller.calling).toBe(true);
  });

  it("starts one call when the button is pressed twice while connecting", async () => {
    // الدوسة التانية أثناء الاتصال كانت بتفتح مكالمة تانية مدفوعة ومايك مفتوح.
    const stop = vi.fn();
    let release;
    const gate = new Promise((resolve) => {
      release = resolve;
    });
    const openSession = vi.fn(async () => "sess-1");
    const startCall = vi.fn(async () => {
      await gate;
      return { stop, state: STREAM_STATE.LIVE };
    });
    const controller = createCallController({ openSession, startCall });

    const first = controller.toggle();
    await controller.toggle();
    release();
    await first;

    expect(openSession).toHaveBeenCalledTimes(1);
    expect(startCall).toHaveBeenCalledTimes(1);
    expect(controller.calling).toBe(true);
  });

  it("tells the screen which conversation the new session owns", async () => {
    // مكالمة من شاشة فاضية: من غير المعرّف ده الترانسكريبت بيتكتب في محادثة محدش شايفها.
    const adopted = vi.fn();
    const stop = vi.fn();
    const controller = createCallController({
      openSession: async () => ({ sessionId: "sess-5", threadId: "thread-77" }),
      startCall: async ({ sessionId, onState }) => {
        expect(sessionId).toBe("sess-5");
        onState(STREAM_STATE.LIVE, "");
        return { stop, state: STREAM_STATE.LIVE };
      },
      onSession: adopted,
    });

    await controller.toggle();

    expect(adopted).toHaveBeenCalledWith({ threadId: "thread-77" });
  });

  it("stays quiet when the session joins the conversation already open", async () => {
    const adopted = vi.fn();
    const controller = createCallController({
      openSession: async () => "sess-6",
      startCall: async () => ({ stop: vi.fn(), state: STREAM_STATE.LIVE }),
      onSession: adopted,
    });

    await controller.toggle();

    expect(adopted).not.toHaveBeenCalled();
  });
});


function sequenceHarness(states, { message = "انقطع الاتصال بالخادم." } = {}) {
  const stop = vi.fn();
  const startCall = vi.fn(async ({ onState }) => {
    for (const state of states) onState(state, state === STREAM_STATE.CLOSED ? "" : message);
    return { stop, state: states.at(-1) };
  });
  const endSession = vi.fn(async () => true);
  const controller = createCallController({
    openSession: vi.fn(async () => "sess-1"),
    startCall,
    endSession,
    onEnd: vi.fn(),
  });
  return { controller, endSession, stop };
}

describe("callControl — the session is closed on the server, not only the socket", () => {
  it("records a failure after the call was live as call_failed, not setup_failed", async () => {
    // المكالمة بدأت والصوت اشتغل، وبعدين وقعت: ده مش فشل إعداد، والسجل لازم يفرّق بينهم.
    const h = sequenceHarness([STREAM_STATE.LIVE, STREAM_STATE.FAILED]);

    await h.controller.toggle();

    expect(h.endSession).toHaveBeenCalledWith({ sessionId: "sess-1", reason: "call_failed" });
  });

  it("names the three close reasons from the state and whether audio ever ran", () => {
    expect(closeReasonFor(STREAM_STATE.CLOSED, true)).toBe("caller_hangup");
    expect(closeReasonFor(STREAM_STATE.CLOSED, false)).toBe("caller_hangup");
    expect(closeReasonFor(STREAM_STATE.FAILED, true)).toBe("call_failed");
    expect(closeReasonFor(STREAM_STATE.UNAVAILABLE, true)).toBe("call_failed");
    expect(closeReasonFor(STREAM_STATE.FAILED, false)).toBe("setup_failed");
    expect(closeReasonFor(STREAM_STATE.REFUSED, false)).toBe("setup_failed");
  });

  it("records a caller hangup when the caller closes the call", async () => {
    const h = harness();

    await h.controller.toggle();
    await h.controller.toggle();

    expect(h.endSession).toHaveBeenCalledTimes(1);
    expect(h.endSession).toHaveBeenCalledWith({ sessionId: "sess-1", reason: "caller_hangup" });
  });

  it("closes a session that failed before any audio as setup_failed", async () => {
    // المايك مرفوض أو السوكت ما فتحش: الجلسة اتعملت على السيرفر وفضلت مفتوحة.
    const h = harness({ state: STREAM_STATE.FAILED, message: "تعذّر فتح الميكروفون." });

    await h.controller.toggle();

    expect(h.endSession).toHaveBeenCalledWith({ sessionId: "sess-1", reason: "setup_failed" });
  });

  it("closes the session once even when the stream reports the end twice", async () => {
    const h = harness({ state: STREAM_STATE.CLOSED, message: "" });

    await h.controller.toggle();
    h.controller.stop();

    expect(h.endSession).toHaveBeenCalledTimes(1);
  });

  it("does not try to close a session the server says does not exist", async () => {
    const h = harness({ state: STREAM_STATE.NOT_FOUND, message: "الجلسة غير موجودة." });

    await h.controller.toggle();

    expect(h.endSession).not.toHaveBeenCalled();
  });

  it("a fresh attempt closes its own session after the previous one ended", async () => {
    // محاولة تانية بعد مكالمة اتقفلت: العدّاد بيتصفّر للمحاولة الجديدة، والسجل
    // الجديد بيتقفل لوحده بدل ما يتخطى لأن القديم اتقفل.
    const h = harness();

    await h.controller.toggle();
    await h.controller.toggle();
    await h.controller.toggle();
    await h.controller.toggle();

    expect(h.endSession).toHaveBeenCalledTimes(2);
  });
});
