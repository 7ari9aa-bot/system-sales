/** H2/L4 for the floating circle: the inactivity prompt states the 30s deadline,
 *  and the circle itself is keyboard-movable with an accessible name. */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";

const mockVoice = {
  calling: true,
  callState: "live",
  callError: null,
  muted: false,
  toggleMute: () => {},
  inactivePrompt: true,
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
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => mockVoice,
}));

import FloatingVoiceCall from "./FloatingVoiceCall";

const html = () =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );

describe("floating voice call — inactivity and keyboard (H2, L4)", () => {
  it("states the 30s deadline in the inactivity prompt", () => {
    const out = html();
    expect(out).toContain('data-testid="floating-voice-inactive"');
    expect(out).toContain("هل ما زلت هنا؟");
    expect(out).toContain("30 ثانية");
    expect(out).toContain("أنا هنا");
  });

  it("names the circle and makes it keyboard-focusable", () => {
    const out = html();
    expect(out).toContain("مكالمة صوتية جارية");
    expect(out).toContain("استخدم الأسهم لنقل الدائرة");
    expect(out).toMatch(/data-testid="floating-voice-circle"[^>]*tabindex="0"/i);
  });
});
