import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";

vi.mock("./VoiceProvider", () => ({
  useVoice: () => ({
    calling: true,
    callState: "live",
    callError: null,
    muted: false,
    toggleMute: () => {},
    inactivePrompt: false,
    clearInactivePrompt: () => {},
    liveSince: Date.now() - 65_000,
    elapsedSeconds: 65,
    setExpanded: () => {},
    endCall: () => {},
    toggleCall: () => {},
    transcript: [],
    interim: null,
    meter: null,
    interruptedCall: null,
    reconnectCall: () => {},
    dismissInterruptedCall: () => {},
  }),
}));

import FloatingVoiceCall from "./FloatingVoiceCall";

describe("floating voice call", () => {
  it("shows the circle with a compact panel: listening state, shared mm:ss timer, mute/expand/end", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <FloatingVoiceCall />
      </I18nProvider>,
    );
    expect(out).toContain('data-testid="floating-voice-circle"');
    expect(out).toContain('data-testid="floating-voice-panel"');
    expect(out).toContain("يستمع…");
    expect(out).toContain("01:05");
    expect(out).toContain('data-testid="floating-voice-mute"');
    expect(out).toContain('data-testid="floating-voice-expand"');
    expect(out).toContain('data-testid="floating-voice-end"');
  });

  it("marks the mute button by its pressed state", () => {
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <FloatingVoiceCall />
      </I18nProvider>,
    );
    expect(out).toContain('aria-pressed="false"');
  });
});
