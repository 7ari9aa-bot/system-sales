// @vitest-environment jsdom
/** Floating call panel placement (live defect, 2026-12-07):
 *  During a live call with the circle at the right edge, the floating panel was
 *  CLIPPED at the right viewport edge — timer/status text off-screen — and its
 *  "إنهاء المكالمة" end button was NOT clickable (the browser tool refused the
 *  click as "not_visible"). The call could only be ended after expanding to
 *  full-screen. Mute and expand worked in the floating panel.
 *
 *  Root cause: the wrapper is positioned by its LEFT edge (`left: pos.x`) with a
 *  shrink-to-fit width, and the 288px panel is `items-end`-aligned inside it — so
 *  with the circle at the right edge the panel's right edge lands past the
 *  viewport. The same widening shifts the CIRCLE when the panel opens (the
 *  wrapper grows toward 288px while its left edge stays at pos.x, so the
 *  right-aligned circle moves right by up to 244px) — that is also the idle
 *  half-clip seen when the circle is dragged to the far right edge.
 *
 *  THE RULE (this file pins it): the whole floating widget — panel AND circle —
 *  stays inside the viewport, and the circle never moves when the panel opens or
 *  closes. The panel opens toward the viewport interior, the circle stays exactly
 *  at its dragged spot, in either direction (the widget is RTL).
 *
 *  Failing-first: on unfixed code the wrapper sits at `left: pos.x` with no width,
 *  so the 288px panel extends past the viewport edge — the geometry assertions
 *  below fail there. (Client render, not SSR: the widget portals to
 *  document.body, which the server renderer cannot do.)
 */
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
  dismissCallFailure: vi.fn(),
  circleDismissed: false,
  dismissCircle: vi.fn(),
};

vi.mock("./VoiceProvider", () => ({
  useVoice: () => mockVoice,
}));

import FloatingVoiceCall, {
  CIRCLE_SIZE,
  PANEL_WIDTH,
  floatingWidgetPlacement,
} from "./FloatingVoiceCall";

const POSITION_KEY = "fihrist:voice-pill-pos";

function setViewport(width, height) {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
  Object.defineProperty(window, "innerHeight", { configurable: true, value: height });
}

function setSavedPosition(pos) {
  if (pos == null) {
    window.localStorage.removeItem(POSITION_KEY);
  } else {
    window.localStorage.setItem(POSITION_KEY, JSON.stringify(pos));
  }
}

const renderWidget = () =>
  render(
    <I18nProvider forceLang="ar">
      <FloatingVoiceCall />
    </I18nProvider>,
  );

/** The wrapper's inline style values, in px (null when not set). */
function wrapperPx() {
  const el = screen.getByTestId("floating-voice-call");
  const read = (key) => {
    const raw = el.style[key];
    if (!raw) return null;
    return Number(String(raw).replace("px", ""));
  };
  return {
    left: read("left"),
    right: read("right"),
    top: read("top"),
    bottom: read("bottom"),
    width: read("width"),
  };
}

/** The circle's on-screen x, from the wrapper's style and the circle
 *  container's alignment margin: at the panel's right edge when the panel
 *  opens left (margin-left auto), at its left edge when it opens right. */
function circleScreenX() {
  const style = wrapperPx();
  const circle = screen.getByTestId("floating-voice-circle");
  const marginLeft = circle.parentElement.style.marginLeft;
  const marginRight = circle.parentElement.style.marginRight;
  if (style.width == null) return null;
  if (marginLeft === "auto") return style.left + style.width - CIRCLE_SIZE;
  if (marginRight === "auto") return style.left;
  return style.left;
}

beforeEach(() => {
  setViewport(1024, 768);
  setSavedPosition(null);
  mockVoice.calling = false;
  mockVoice.callState = "idle";
  mockVoice.interruptedCall = null;
  mockVoice.callFailure = null;
  mockVoice.inactivePrompt = false;
  mockVoice.transcript = [];
  mockVoice.interim = null;
  mockVoice.elapsedSeconds = 0;
});

afterEach(() => {
  cleanup();
  setSavedPosition(null);
});

describe("floating panel placement — live call at the right edge", () => {
  it("keeps the whole 288px panel inside the viewport (end button reachable)", () => {
    // The live check's position: the circle dragged to the far right edge.
    setSavedPosition({ x: 972, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(screen.getByTestId("floating-voice-panel")).toBeTruthy();
    expect(screen.getByTestId("floating-voice-end")).toBeTruthy();
    const style = wrapperPx();
    expect(style.left).not.toBeNull();
    expect(style.width).toBe(PANEL_WIDTH);
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + style.width).toBeLessThanOrEqual(1024);
  });

  it("keeps the circle exactly where it was dragged when the panel opens", () => {
    setSavedPosition({ x: 972, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(circleScreenX()).toBe(972);
  });
});

describe("floating panel placement — live call at the left edge", () => {
  it("keeps the whole panel inside the viewport (it opens to the right)", () => {
    setSavedPosition({ x: 8, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(screen.getByTestId("floating-voice-panel")).toBeTruthy();
    const style = wrapperPx();
    expect(style.left).not.toBeNull();
    expect(style.width).toBe(PANEL_WIDTH);
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + style.width).toBeLessThanOrEqual(1024);
  });

  it("keeps the circle exactly where it was dragged when the panel opens", () => {
    setSavedPosition({ x: 8, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(circleScreenX()).toBe(8);
  });
});

describe("floatingWidgetPlacement — pure geometry", () => {
  const at = (pos, viewportWidth, viewportHeight, wide) =>
    floatingWidgetPlacement({ pos, viewportWidth, viewportHeight, wide });

  /** The circle's on-screen x from a placement. */
  const circleX = (placement) =>
    placement.circleAtRight
      ? placement.left + placement.width - CIRCLE_SIZE
      : placement.left;

  it("opens the panel left at the right edge, circle unmoved", () => {
    const p = at({ x: 972, y: 600 }, 1024, 768, true);
    expect(p).toEqual({ left: 728, top: null, bottom: 124, width: 288, circleAtRight: true });
    expect(p.left + p.width).toBeLessThanOrEqual(1024);
    expect(circleX(p)).toBe(972);
  });

  it("opens the panel right at the left edge, circle unmoved", () => {
    const p = at({ x: 8, y: 600 }, 1024, 768, true);
    expect(p).toEqual({ left: 8, top: null, bottom: 124, width: 288, circleAtRight: false });
    expect(circleX(p)).toBe(8);
  });

  it("opens the panel right in the middle, where it fits", () => {
    const p = at({ x: 400, y: 600 }, 1024, 768, true);
    expect(p.left).toBe(400);
    expect(p.circleAtRight).toBe(false);
    expect(circleX(p)).toBe(400);
  });

  it("fits the panel on a narrow phone viewport", () => {
    const p = at({ x: 308, y: 600 }, 360, 640, true);
    expect(p.left).toBeGreaterThanOrEqual(0);
    expect(p.left + p.width).toBeLessThanOrEqual(360);
    expect(circleX(p)).toBe(308);
  });

  it("clamps a stale saved position from a wider window", () => {
    const p = at({ x: 1500, y: 100 }, 1024, 768, true);
    expect(p.left + p.width).toBeLessThanOrEqual(1024);
    expect(circleX(p)).toBe(972);
  });

  it("idle is the clamped circle alone — no panel width, no bottom anchor", () => {
    const p = at({ x: 972, y: 600 }, 1024, 768, false);
    expect(p).toEqual({ left: 972, top: 600, bottom: null, width: 44, circleAtRight: false });
  });

  it("the circle never moves between wide and idle for the same position", () => {
    for (const pos of [{ x: 8, y: 100 }, { x: 400, y: 300 }, { x: 972, y: 600 }]) {
      const wide = at(pos, 1024, 768, true);
      const idle = at(pos, 1024, 768, false);
      expect(circleX(wide)).toBe(circleX(idle));
    }
  });
});

describe("floating panel placement — status cards are 288px too", () => {
  it("keeps the reconnect card inside the viewport at the right edge", () => {
    setSavedPosition({ x: 972, y: 600 });
    mockVoice.calling = false;
    mockVoice.interruptedCall = { threadId: "th-1", at: Date.now() - 5_000 };
    renderWidget();
    expect(screen.getByTestId("floating-voice-reconnect")).toBeTruthy();
    const style = wrapperPx();
    expect(style.width).toBe(PANEL_WIDTH);
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + style.width).toBeLessThanOrEqual(1024);
    expect(circleScreenX()).toBe(972);
  });

  it("keeps the panel inside a narrow phone viewport", () => {
    setViewport(360, 640);
    setSavedPosition({ x: 308, y: 500 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(screen.getByTestId("floating-voice-panel")).toBeTruthy();
    const style = wrapperPx();
    expect(style.width).toBe(PANEL_WIDTH);
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + style.width).toBeLessThanOrEqual(360);
    expect(circleScreenX()).toBe(308);
  });
});
describe("floating panel placement — idle circle never half-clipped", () => {
  it("keeps the idle circle fully inside the viewport at the right edge", () => {
    setSavedPosition({ x: 972, y: 600 });
    mockVoice.calling = false;
    renderWidget();
    expect(screen.getByTestId("floating-voice-circle")).toBeTruthy();
    expect(screen.queryByTestId("floating-voice-panel")).toBeNull();
    const style = wrapperPx();
    expect(style.left).not.toBeNull();
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + CIRCLE_SIZE).toBeLessThanOrEqual(1024);
  });

  it("does not move the circle when the panel closes (live -> idle, same spot)", () => {
    setSavedPosition({ x: 972, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    const liveCircleX = circleScreenX();
    cleanup();

    mockVoice.calling = false;
    mockVoice.callState = "idle";
    renderWidget();
    const idleCircleX = circleScreenX();

    expect(liveCircleX).toBe(972);
    expect(idleCircleX).toBe(972);
    expect(liveCircleX).toBe(idleCircleX);
  });

  it("re-clamps the saved position when the viewport narrows (resize)", () => {
    // Saved at the right edge of a wide window, then the window narrows.
    setViewport(1600, 900);
    setSavedPosition({ x: 1548, y: 600 });
    mockVoice.calling = false;
    renderWidget();
    expect(wrapperPx().left).toBe(1548);
    setViewport(1024, 768);
    act(() => {
      window.dispatchEvent(new window.Event("resize"));
    });
    expect(wrapperPx().left).toBe(972);
  });
});
