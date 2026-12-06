/** V1 (Settings Phase 5) — a call that fails to connect must SAY so.
 *
 *  Live 2026-12-06: a voice call that failed to connect showed "Connecting…
 *  00:00" for a few seconds, then quietly returned to the idle circle — no
 *  error, no retry. The state machine DID record the failure (callError),
 *  but no surface rendered it once the panel closed: the panel only renders
 *  while calling, the full-screen view only while expanded-and-calling, and
 *  the composer (the one place callError is shown) lives on another page.
 *  The idle circle must carry the failure with a retry, next to the circle
 *  the owner is already looking at.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";

const voiceState = {
  calling: false,
  callState: "idle",
  callError: null,
  callFailure: null,
  muted: false,
  toggleMute: () => {},
  inactivePrompt: false,
  clearInactivePrompt: () => {},
  liveSince: null,
  elapsedSeconds: 0,
  setExpanded: () => {},
  endCall: () => {},
  toggleCall: () => {},
  dismissCallFailure: () => {},
  transcript: [],
  interim: null,
  meter: null,
  interruptedCall: null,
  reconnectCall: () => {},
  dismissInterruptedCall: () => {},
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => voiceState,
}));

import FloatingVoiceCall from "./FloatingVoiceCall";

function render() {
  return renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );
}

describe("floating voice call failure state", () => {
  it("shows the connection failure with a retry after the call ends", () => {
    Object.assign(voiceState, {
      calling: false,
      callState: "idle",
      callError: "تعذّر بدء المكالمة، يرجى المحاولة مرة أخرى.",
      callFailure: { kind: "connection", message: "تعذّر بدء المكالمة، يرجى المحاولة مرة أخرى." },
      interruptedCall: null,
    });
    const out = render();
    expect(out).toContain('data-testid="floating-voice-error"');
    expect(out).toContain("تعذّر بدء المكالمة، يرجى المحاولة مرة أخرى.");
    expect(out).toContain('data-testid="floating-voice-retry"');
    expect(out).toContain("حاول مرة أخرى");
  });

  it("shows the mic-specific instruction when the mic is the problem", () => {
    Object.assign(voiceState, {
      calling: false,
      callState: "idle",
      callError: "تعذّر تشغيل الميكروفون على هذا المتصفح.",
      callFailure: { kind: "mic", message: "تعذّر تشغيل الميكروفون على هذا المتصفح." },
      interruptedCall: null,
    });
    const out = render();
    expect(out).toContain('data-testid="floating-voice-error"');
    expect(out).toContain("تعذّر تشغيل الميكروفون على هذا المتصفح.");
    expect(out).toContain('data-testid="floating-voice-retry"');
  });

  it("shows nothing once a call is live or connecting", () => {
    Object.assign(voiceState, {
      calling: true,
      callState: "opening",
      callError: null,
      callFailure: null,
      interruptedCall: null,
    });
    const out = render();
    expect(out).not.toContain('data-testid="floating-voice-error"');
    expect(out).toContain('data-testid="floating-voice-panel"');
  });

  it("shows nothing when there is no failure", () => {
    Object.assign(voiceState, {
      calling: false,
      callState: "idle",
      callError: null,
      callFailure: null,
      interruptedCall: null,
    });
    const out = render();
    expect(out).not.toContain('data-testid="floating-voice-error"');
    expect(out).toContain('data-testid="floating-voice-circle"');
  });

  it("leaves a dropped call to the reconnect card instead of doubling it", () => {
    Object.assign(voiceState, {
      calling: false,
      callState: "idle",
      callError: "المكالمة اتقطعت قبل ما تخلص.",
      callFailure: { kind: "connection", message: "المكالمة اتقطعت قبل ما تخلص." },
      interruptedCall: { threadId: "th-1", at: Date.now() },
    });
    const out = render();
    expect(out).not.toContain('data-testid="floating-voice-error"');
    expect(out).toContain('data-testid="floating-voice-reconnect"');
  });
});
