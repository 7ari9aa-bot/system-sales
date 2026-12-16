/** F-04.2 — المكالمة اللي بتقع وسط الكلام لازم تقول للمتصل إنها وقعت.
 *
 *  العيب اللي اتقاس على الإنتاج: السوكت كان بيقفل، `streamStateForClose` بترجع CLOSED،
 *  والكومبوزر بيمسح رسالة CLOSED (لأن معناها إن المتصل هو اللي قفل) فالمتصل ما كانش
 *  بيشوف أي نص، والشاشة كانت ترجع للنص الافتراضي «تعذّر بدء المكالمة» — وهي كانت يعملة
 *  وسمع فيها رد. الاختبارات دي بتقيس تلات حاجات: الحالة نفسها، ونص الشاشة، والنص اللي
 *  بيوصل للكومبوزر.
 */
import { describe, expect, it, vi } from "vitest";
import {
  STREAM_STATE,
  describeStreamState,
  stateForUnexpectedClose,
} from "./browserCall";
import { screenView } from "./VoiceScreen";
import { createCallController } from "../components/salesAssistant/callControl";

describe("stateForUnexpectedClose", () => {
  it("names a call that dropped after it was live", () => {
    expect(stateForUnexpectedClose({ code: 1006, wasLive: true })).toBe(STREAM_STATE.DROPPED);
  });

  it("keeps the setup failure when the call never got live", () => {
    expect(stateForUnexpectedClose({ code: 1006, wasLive: false })).toBe(STREAM_STATE.CLOSED);
  });

  it("keeps a server refusal a refusal even if the call had been live", () => {
    expect(stateForUnexpectedClose({ code: 1008, wasLive: true })).toBe(STREAM_STATE.REFUSED);
    expect(stateForUnexpectedClose({ code: 1011, wasLive: true })).toBe(STREAM_STATE.UNAVAILABLE);
  });
});

describe("the dropped call tells the caller", () => {
  const text = describeStreamState(STREAM_STATE.DROPPED);

  it("is a real sentence with a next step, not an empty string", () => {
    expect(text.trim().length).toBeGreaterThan(15);
    expect(text).toContain("انقطعت");
    expect(text).toContain("الاتصال مرة أخرى");
  });

  it("does not reuse the refusal or the caller-hangup wording", () => {
    expect(text).not.toBe(describeStreamState(STREAM_STATE.CLOSED));
    expect(text).not.toBe(describeStreamState(STREAM_STATE.FAILED));
    expect(text).not.toContain("تعذّر بدء المكالمة");
  });

  it("reaches the screen instead of the default 'could not start' line", () => {
    const view = screenView({ state: "dropped" });
    expect(view.text).toContain("انقطعت");
    expect(view.failed).toBe(true);
  });
});

describe("the composer publishes the dropped text", () => {
  function harness(state, message) {
    const changes = [];
    const controller = createCallController({
      openSession: vi.fn(async () => "sess-1"),
      startCall: vi.fn(async ({ onState }) => {
        onState(state, message);
        return { stop: vi.fn(), state };
      }),
      endSession: vi.fn(async () => true),
      onChange: (payload) => changes.push(payload),
      onEnd: vi.fn(),
    });
    return { controller, changes };
  }

  it("shows the sentence for a dropped call", async () => {
    const message = describeStreamState(STREAM_STATE.DROPPED);
    const h = harness(STREAM_STATE.DROPPED, message);

    await h.controller.toggle();

    expect(h.changes.at(-1)).toEqual({
      calling: false,
      error: message,
      state: STREAM_STATE.DROPPED,
    });
  });

  it("still shows nothing when the caller hung up on purpose", async () => {
    const h = harness(STREAM_STATE.CLOSED, "تم إنهاء المكالمة.");

    await h.controller.toggle();

    expect(h.changes.at(-1)).toEqual({ calling: false, error: null, state: STREAM_STATE.CLOSED });
  });
});
