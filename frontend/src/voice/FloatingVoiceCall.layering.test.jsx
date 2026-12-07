/** Modal layering (sweep item d, 2026-12-07):
 *  The floating circle sat at z-[70], ABOVE every modal (z-50) — so a click
 *  meant for the customer drawer (its close X, which the circle covered)
 *  landed on the idle circle and started a live mic call. There is no
 *  auto-start in the code; the defect is layering, proven by the page-sweep
 *  round (worker D).
 *
 *  THE RULE (one shared rule, in the one component that renders the widget):
 *  the widget's stacking follows its call state — idle it drops below the
 *  modal floor (z-40), live it stays above (z-[70]) so mute / expand / end
 *  stay reachable mid-call. Idle is ALWAYS below modal level (not only when
 *  a modal is open): no modal-open detection, no per-modal wiring, so any
 *  current or future modal at z-50+ is automatically safe. Raising the
 *  drawer alone was ruled out (it would hide live-call controls); hiding
 *  the idle circle while a modal is open was ruled out (it needs modal-open
 *  detection, and several hand-rolled modals lack role="dialog").
 *
 *  Failing-first: on unfixed code the idle wrapper is z-[70], above the
 *  drawer — the idle tests and the drawer integration test fail there.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import CustomerDrawer from "@/components/customers/CustomerDrawer";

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
  dismissCallFailure: vi.fn(),
  circleDismissed: false,
  dismissCircle: vi.fn(),
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => mockVoice,
}));

import FloatingVoiceCall from "./FloatingVoiceCall";

/** Tailwind z class -> number, so the rule is pinned numerically, not by string. */
function zOf(classAttr) {
  const m = String(classAttr || "").match(/z-(?:\[(\d+)\]|(\d+))/);
  if (!m) return null;
  return Number(m[1] ?? m[2]);
}

/** The wrapper's class attribute, from the static markup. */
function circleZ(html) {
  const m = html.match(/data-testid="floating-voice-call"[^>]*class="([^"]*)"/);
  if (!m) return null;
  return zOf(m[1]);
}

/** The customer drawer's root class attribute (the only `fixed inset-0` root). */
function drawerZ(html) {
  const m = html.match(/class="fixed inset-0 z-(\d+)[^"]*"/);
  if (!m) return null;
  return Number(m[1]);
}

const renderCircle = () =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );

const renderCircleWithDrawer = () =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <CustomerDrawer customer={{ id: "c-1", name: "عميل اختبار" }} onClose={() => {}} />
      <FloatingVoiceCall />
    </I18nProvider>,
  );

describe("floating voice layering — idle circle below the modal floor", () => {
  it("renders the idle circle at z-40, below every modal's z-50", () => {
    mockVoice.calling = false;
    mockVoice.callState = "idle";
    mockVoice.interruptedCall = null;
    mockVoice.callFailure = null;
    const out = renderCircle();
    expect(out).toContain('data-testid="floating-voice-circle"');
    expect(circleZ(out)).toBe(40);
  });

  it("renders the reconnect card below the modal floor too (it is not a live call)", () => {
    mockVoice.calling = false;
    mockVoice.callState = "idle";
    mockVoice.interruptedCall = { threadId: "th-1", at: Date.now() - 5_000 };
    mockVoice.callFailure = null;
    const out = renderCircle();
    expect(out).toContain('data-testid="floating-voice-reconnect"');
    expect(circleZ(out)).toBe(40);
  });

  it("renders the error card below the modal floor too (it is not a live call)", () => {
    mockVoice.calling = false;
    mockVoice.callState = "idle";
    mockVoice.interruptedCall = null;
    mockVoice.callFailure = { message: "تعذّر الاتصال" };
    const out = renderCircle();
    expect(out).toContain('data-testid="floating-voice-error"');
    expect(circleZ(out)).toBe(40);
  });
});

describe("floating voice layering — live call stays above modals", () => {
  it("renders a live call at z-[70] with its controls reachable", () => {
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.interruptedCall = null;
    mockVoice.callFailure = null;
    mockVoice.elapsedSeconds = 65;
    mockVoice.transcript = [];
    mockVoice.interim = null;
    const out = renderCircle();
    expect(circleZ(out)).toBe(70);
    expect(out).toContain('data-testid="floating-voice-panel"');
    expect(out).toContain('data-testid="floating-voice-mute"');
    expect(out).toContain('data-testid="floating-voice-end"');
  });
});

describe("floating voice layering — against the real customer drawer", () => {
  it("idle circle sits BELOW the drawer, so a drawer click can never hit it", () => {
    mockVoice.calling = false;
    mockVoice.callState = "idle";
    mockVoice.interruptedCall = null;
    mockVoice.callFailure = null;
    const out = renderCircleWithDrawer();
    expect(drawerZ(out)).toBe(50);
    expect(circleZ(out)).not.toBeNull();
    expect(circleZ(out)).toBeLessThan(drawerZ(out));
  });

  it("live call stays ABOVE the drawer, so end/mute stay reachable mid-call", () => {
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.interruptedCall = null;
    mockVoice.callFailure = null;
    mockVoice.elapsedSeconds = 65;
    mockVoice.transcript = [];
    mockVoice.interim = null;
    const out = renderCircleWithDrawer();
    expect(drawerZ(out)).toBe(50);
    expect(circleZ(out)).toBeGreaterThan(drawerZ(out));
    expect(out).toContain('data-testid="floating-voice-end"');
  });
});
