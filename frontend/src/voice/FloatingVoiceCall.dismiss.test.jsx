// @vitest-environment jsdom
/** Floating voice circle — dismissible, smaller, same shape as the big orb
 *  (HAMED's order, 2026-12-07):
 *    (1) the idle circle can be dismissed with a small ×, and it comes back
 *        when a call starts (the "تحدّث معي" entry) or on the next sign-in;
 *    (2) the circle is 44px, not 56px — visibly smaller, still the 44pt
 *        minimum touch target;
 *    (3) the circle looks like the big circle on the full-screen page: no
 *        hard ring around it, the orb's own glow blooms outside it, and a
 *        reactive halo ring leaves the orb on voice peaks — the same rings
 *        the 3D scene draws.
 *
 *  Failing-first: on the old code there is no dismiss control, the button is
 *  h-14 w-14 with a hard ring-card ring, and the fallback orb has no halo
 *  ring and a 62% core that reads as a dot inside a disc.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

const mockVoice = {
  calling: false,
  callState: "idle",
  callError: null,
  callFailure: null,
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
  circleDismissed: false,
  dismissCircle: vi.fn(),
  restoreCircle: vi.fn(),
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => mockVoice,
}));

import FloatingVoiceCall, { CIRCLE_SIZE } from "./FloatingVoiceCall";

afterEach(() => {
  cleanup();
  mockVoice.calling = false;
  mockVoice.callState = "idle";
  mockVoice.callFailure = null;
  mockVoice.interruptedCall = null;
  mockVoice.circleDismissed = false;
  mockVoice.dismissCircle.mockClear();
  mockVoice.restoreCircle.mockClear();
  mockVoice.toggleCall.mockClear();
});

const renderIdle = () =>
  render(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );

describe("floating voice circle — dismissible (1)", () => {
  it("shows a small dismiss control on the idle circle", () => {
    renderIdle();
    const dismiss = screen.getByTestId("floating-voice-circle-dismiss");
    expect(dismiss).toBeTruthy();
    expect(dismiss.getAttribute("aria-label")).toContain("إخفاء الدائرة");
    // The circle itself is still there, ready to start a call.
    expect(screen.getByTestId("floating-voice-circle")).toBeTruthy();
  });

  it("clicking dismiss calls voice.dismissCircle and does NOT start a call", () => {
    renderIdle();
    fireEvent.click(screen.getByTestId("floating-voice-circle-dismiss"));
    expect(mockVoice.dismissCircle).toHaveBeenCalledTimes(1);
    expect(mockVoice.toggleCall).not.toHaveBeenCalled();
  });

  it("leaves a discoverable restore tab once dismissed (UX pass part 2, finding 8)", () => {
    mockVoice.circleDismissed = true;
    renderIdle();
    expect(screen.queryByTestId("floating-voice-circle")).toBeNull();
    const restore = screen.getByTestId("floating-voice-restore");
    expect(restore.getAttribute("aria-label")).toContain("إظهار زر الصوت");
    // The tab hugs the edge mid-height: it must not sit over the bottom
    // primary actions the circle was dismissed to uncover.
    expect(restore.className).toContain("top-1/2");
    expect(restore.className).not.toContain("bottom-");
    fireEvent.click(restore);
    expect(mockVoice.restoreCircle).toHaveBeenCalledTimes(1);
    expect(mockVoice.toggleCall).not.toHaveBeenCalled();
  });

  it("docks inside the sidebar slot when one exists, never over content", async () => {
    const mount = document.createElement("div");
    mount.setAttribute("data-voice-orb-mount", "");
    document.body.appendChild(mount);
    try {
      renderIdle();
      const widget = await screen.findByTestId("floating-voice-call");
      // Portalled into the reserved sidebar slot: relative, not fixed.
      expect(mount.contains(widget)).toBe(true);
      expect(widget.className).toContain("relative");
      expect(widget.className).not.toContain("fixed");
      expect(widget.className).not.toContain("284px");
    } finally {
      mount.remove();
    }
  });

  it("shows the circle again while a call runs, even when it was dismissed", () => {
    mockVoice.circleDismissed = true;
    mockVoice.calling = true;
    mockVoice.callState = "live";
    renderIdle();
    expect(screen.getByTestId("floating-voice-circle")).toBeTruthy();
  });

  it("offers no dismiss control while a call is live — the panel ends the call", () => {
    mockVoice.calling = true;
    mockVoice.callState = "live";
    renderIdle();
    expect(screen.queryByTestId("floating-voice-circle-dismiss")).toBeNull();
    expect(screen.getByTestId("floating-voice-end")).toBeTruthy();
  });

  it("offers no dismiss control while a reconnect offer is showing", () => {
    mockVoice.interruptedCall = { threadId: "th-1", at: Date.now() - 5_000 };
    renderIdle();
    expect(screen.queryByTestId("floating-voice-circle-dismiss")).toBeNull();
    expect(screen.getByTestId("floating-voice-reconnect")).toBeTruthy();
  });
});

describe("floating voice circle — smaller (2)", () => {
  it("is 44px, not 56px", () => {
    expect(CIRCLE_SIZE).toBe(44);
    renderIdle();
    const button = screen.getByTestId("floating-voice-circle");
    expect(button.className).toContain("h-11");
    expect(button.className).toContain("w-11");
    expect(button.className).not.toContain("h-14");
  });
});

describe("floating voice circle — same shape as the big orb (3)", () => {
  it("has no hard border ring around the circle — the orb's own glow is the edge", () => {
    renderIdle();
    const button = screen.getByTestId("floating-voice-circle");
    expect(button.className).not.toContain("ring-card");
    expect(button.className).not.toMatch(/ring-2/);
  });

  it("renders the orb's reactive halo ring, like the 3D scene's ripples", () => {
    renderIdle();
    expect(screen.getByTestId("voice-orb-halo-ring")).toBeTruthy();
  });
});
