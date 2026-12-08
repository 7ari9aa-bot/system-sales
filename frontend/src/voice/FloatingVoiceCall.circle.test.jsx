/** Floating voice, rebuilt as a circle (HAMED's spec, 2026-12-06):
 *  (a) an idle circle is visible so voice can start from any dashboard page;
 *  (b) tapping it starts the session / opens the compact panel;
 *  (e) the timer is single-source-of-truth (elapsedSeconds from the provider);
 *  (f) the circle is small, round and draggable — it never is a wide bar;
 *  (g) the live transcript shows in the compact panel.
 *
 *  Failing-first: on the old pill none of this exists — no circle testid, no
 *  panel, no transcript, and the timer came from the pill's own liveSince.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";

const mockVoice = {
  calling: false,
  callState: "idle",
  callError: null,
  muted: false,
  toggleMute: vi.fn(),
  inactivePrompt: false,
  clearInactivePrompt: () => {},
  liveSince: null,
  elapsedSeconds: 0,
  setExpanded: vi.fn(),
  endCall: vi.fn(),
  toggleCall: vi.fn(),
  transcript: [],
  interim: null,
  meter: null,
  interruptedCall: null,
  reconnectCall: vi.fn(),
  dismissInterruptedCall: vi.fn(),
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => mockVoice,
}));

import FloatingVoiceCall, { clampCirclePosition } from "./FloatingVoiceCall";

const html = () =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );

describe("floating voice circle — idle (a, b)", () => {
  it("shows a small round idle circle with a start label, and no call controls", () => {
    mockVoice.calling = false;
    mockVoice.interruptedCall = null;
    const out = html();
    expect(out).toContain('data-testid="floating-voice-circle"');
    expect(out).toMatch(/rounded-full/);
    expect(out).toContain("ابدأ مكالمة صوتية");
    expect(out).not.toContain('data-testid="floating-voice-mute"');
    expect(out).not.toContain('data-testid="floating-voice-panel"');
  });
});

describe("floating voice circle — live panel (b, e, g)", () => {
  it("tapping the circle opens a compact panel with the transcript and controls", () => {
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 65;
    // liveSince disagrees on purpose: the panel must trust the provider's
    // single timer, not its own clock (the old 00:00-vs-00:14 desync).
    mockVoice.liveSince = Date.now() - 14_000;
    mockVoice.transcript = [
      { role: "user", text: "كام قميص اتباع النهاردة؟" },
      { role: "assistant", text: "اتباع 12 قميص." },
    ];
    mockVoice.interim = { role: "user", text: "كام…" };
    const out = html();
    expect(out).toContain('data-testid="floating-voice-circle"');
    expect(out).toContain('data-testid="floating-voice-panel"');
    expect(out).toContain("01:05");
    expect(out).not.toContain("00:14");
    expect(out).toContain("كام قميص اتباع النهاردة؟");
    expect(out).toContain("اتباع 12 قميص.");
    expect(out).toContain("كام…");
    expect(out).toContain('data-testid="floating-voice-mute"');
    expect(out).toContain('data-testid="floating-voice-expand"');
    expect(out).toContain('data-testid="floating-voice-end"');
  });

  it("names the live circle as a circle — the old 'bar' text is gone", () => {
    mockVoice.calling = true;
    const out = html();
    expect(out).toContain("مكالمة صوتية جارية");
    expect(out).toContain("استخدم الأسهم لنقل الدائرة");
  });
});

describe("floating voice circle — reload recovery (c)", () => {
  it("shows a reconnect offer when a live call was killed by a full page load", () => {
    mockVoice.calling = false;
    mockVoice.callState = "idle";
    mockVoice.interruptedCall = { threadId: "th-1", at: Date.now() - 5_000 };
    const out = html();
    expect(out).toContain('data-testid="floating-voice-reconnect"');
    expect(out).toContain('data-testid="floating-voice-reconnect-button"');
    expect(out).toContain("انقطعت المكالمة");
  });
});

describe("floating voice circle — drag bounds (f)", () => {
  it("clamps the dragged circle inside the viewport so it can never hide off-screen", () => {
    // 44px circle (HAMED 2026-12-07): 800 - 44 - 8 - 8 (badge overhang) = 740, 600 - 44 - 8 = 548.
    expect(clampCirclePosition({ x: 5000, y: 5000 }, 800, 600)).toEqual({ x: 740, y: 548 });
    // Top is the page-title gutter (72), not the old 8: see gutter test file.
    expect(clampCirclePosition({ x: -50, y: -20 }, 800, 600)).toEqual({ x: 8, y: 72 });
    expect(clampCirclePosition({ x: 100, y: 200 }, 800, 600)).toEqual({ x: 100, y: 200 });
  });
});
