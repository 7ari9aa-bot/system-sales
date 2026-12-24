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
  // Free floating placement is now the inbox/channels legacy only
  // (HAMED 2026-12-24 exception); elsewhere the circle docks in the
  // sidebar. This suite pins the legacy geometry, so it runs there.
  window.history.pushState({}, "", "/inbox");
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
    expect(circleScreenX()).toBe(948);
  });
});

describe("floating panel placement — saved position at the left edge (docks right)", () => {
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

  it("keeps a saved left-edge position clamped in place (inbox legacy), panel inside", () => {
    // HAMED 2026-12-24: inbox is excepted from the dock/gutter rules —
    // the circle keeps its exact previous free placement, clamped to
    // the viewport margin, and the panel opens toward the interior.
    setSavedPosition({ x: 8, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 27;
    renderWidget();
    expect(circleScreenX()).toBe(24);
    const style = wrapperPx();
    expect(style.left).toBeGreaterThanOrEqual(0);
    expect(style.left + style.width).toBeLessThanOrEqual(1024);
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
    expect(p).toEqual({ left: 704, top: null, bottom: 124, width: 288, circleAtRight: true, opensDown: false });
    expect(p.left + p.width).toBeLessThanOrEqual(1024);
    expect(circleX(p)).toBe(948);
  });

  it("opens the panel right at the left edge, circle unmoved", () => {
    const p = at({ x: 8, y: 600 }, 1024, 768, true);
    expect(p).toEqual({ left: 24, top: null, bottom: 124, width: 288, circleAtRight: false, opensDown: false });
    expect(circleX(p)).toBe(24);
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
    expect(circleX(p)).toBe(284);
  });

  it("clamps a stale saved position from a wider window", () => {
    const p = at({ x: 1500, y: 100 }, 1024, 768, true);
    expect(p.left + p.width).toBeLessThanOrEqual(1024);
    expect(circleX(p)).toBe(948);
  });

  it("idle is the clamped circle alone — no panel width, no bottom anchor", () => {
    const p = at({ x: 972, y: 600 }, 1024, 768, false);
    expect(p).toEqual({ left: 948, top: 600, bottom: null, width: 44, circleAtRight: false, opensDown: false });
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
    expect(circleScreenX()).toBe(948);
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
    expect(circleScreenX()).toBe(284);
  });
});
describe("floating panel placement — hide badge never under the scrollbar (live defect, 2026-12-07)", () => {
  // The idle circle at the far right edge: its dismiss × badge sticks out 8px
  // past the circle's top-end corner (-top-2 -end-2). The old clamp let the
  // circle's right edge sit MARGIN from the layout viewport edge, so the
  // badge's right edge landed exactly ON the viewport edge — under a classic
  // (Windows) scrollbar, whose width window.innerWidth includes. THE RULE:
  // circle + badge must end MARGIN inside the VISIBLE width.
  it("reserves the badge overhang in the clamp (pure)", () => {
    const p = floatingWidgetPlacement({
      pos: { x: 2000, y: 100 },
      viewportWidth: 1024,
      viewportHeight: 768,
      wide: false,
    });
    expect(p.left + CIRCLE_SIZE + 8).toBeLessThanOrEqual(1024 - 16);
    expect(p.left).toBe(948);
  });

  it("keeps the badge inside the visible width when a classic scrollbar takes space (render)", () => {
    // innerWidth (1024) includes the scrollbar; clientWidth (1009) is the
    // visible width. The circle must clamp to the visible width, not the
    // layout width.
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 1024 });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: 768 });
    Object.defineProperty(document.documentElement, "clientWidth", {
      configurable: true,
      value: 1009,
    });
    Object.defineProperty(document.documentElement, "clientHeight", {
      configurable: true,
      value: 753,
    });
    try {
      setSavedPosition({ x: 2000, y: 600 });
      mockVoice.calling = false;
      renderWidget();
      // visible width 1009: max x = 1009 - 44 (circle) - 16 (margin) - 8 (badge)
      expect(wrapperPx().left).toBe(933);
    } finally {
      Object.defineProperty(document.documentElement, "clientWidth", {
        configurable: true,
        value: 0,
      });
      Object.defineProperty(document.documentElement, "clientHeight", {
        configurable: true,
        value: 0,
      });
    }
  });
});

describe("floating panel placement — panel never clips at the top edge (live defect, 2026-12-07)", () => {
  // Live check: circle dragged to ~180px from the top, panel opens, its top
  // edge + rounded corners extend above the screen (y < 0). The PR #170
  // bottom anchor grows the panel UPWARD from the circle, so a tall stack
  // (panel with transcript + status card, up to ~280px) overflows the top
  // when the circle is near it. THE RULE: the panel opens DOWNWARD from the
  // circle when the stack does not fit above it, and the circle never moves
  // either way. The component estimates the stack at its MAXIMUM (transcript
  // length is unbounded by wrapping), so a flip can happen earlier than
  // strictly necessary, never later.
  const STACK = 272; // full stack: inactive card 40 + gap 8 + panel max 224
  const atWide = (pos, viewportWidth, viewportHeight, stackHeight) =>
    floatingWidgetPlacement({ pos, viewportWidth, viewportHeight, wide: true, stackHeight });

  it("a saved near-top position is pulled into the bottom band and opens upward (pure)", () => {
    // Live-review round 4: the circle cannot sit near the top any more
    // (it covered every title that scrolled under it), so the stack
    // always has room above it on a tall viewport.
    const p = atWide({ x: 400, y: 180 }, 1024, 768, STACK);
    expect(p.opensDown).toBe(false);
    expect(p.top).toBeNull();
    expect(p.bottom).toBe(768 - 488 - CIRCLE_SIZE);
    expect(p.left).toBe(400);
    expect(p.circleAtRight).toBe(false);
  });

  it("still opens upward when the stack fits above the circle (pure)", () => {
    const p = atWide({ x: 400, y: 600 }, 1024, 768, STACK);
    expect(p.opensDown).toBe(false);
    expect(p.bottom).toBe(124);
    expect(p.top).toBeNull();
  });

  it("opens downward on a short viewport when below is roomier (pure)", () => {
    // viewport 500px tall: bottom band starts at y=220; upRoom 196,
    // downRoom 212, stack 272 fits neither — below is roomier.
    const p = atWide({ x: 400, y: 100 }, 1024, 500, STACK);
    expect(p.opensDown).toBe(true);
    expect(p.top).toBe(220);
  });

  it("opens upward in the component from a saved near-top position (render)", () => {
    setSavedPosition({ x: 400, y: 180 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 5;
    renderWidget();
    expect(screen.getByTestId("floating-voice-panel")).toBeTruthy();
    expect(screen.getByTestId("floating-voice-end")).toBeTruthy();
    const style = wrapperPx();
    expect(style.top).toBeNull();
    expect(style.bottom).toBe(768 - 488 - CIRCLE_SIZE);
    expect(screen.getByTestId("floating-voice-call").className).not.toContain("flex-col-reverse");
  });

  it("still opens upward in the component when there is room above (render)", () => {
    setSavedPosition({ x: 400, y: 600 });
    mockVoice.calling = true;
    mockVoice.callState = "live";
    mockVoice.elapsedSeconds = 5;
    renderWidget();
    expect(screen.getByTestId("floating-voice-panel")).toBeTruthy();
    const style = wrapperPx();
    expect(style.bottom).toBe(124);
    expect(style.top).toBeNull();
    expect(screen.getByTestId("floating-voice-call").className).not.toContain("flex-col-reverse");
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

    expect(liveCircleX).toBe(948);
    expect(idleCircleX).toBe(948);
    expect(liveCircleX).toBe(idleCircleX);
  });

  it("re-clamps the saved position when the viewport narrows (resize)", () => {
    // Saved at the right edge of a wide window, then the window narrows.
    setViewport(1600, 900);
    setSavedPosition({ x: 1524, y: 600 });
    mockVoice.calling = false;
    renderWidget();
    expect(wrapperPx().left).toBe(1524);
    setViewport(1024, 768);
    act(() => {
      window.dispatchEvent(new window.Event("resize"));
    });
    expect(wrapperPx().left).toBe(948);
  });
});
