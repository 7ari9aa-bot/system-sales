/** The floating voice call, rebuilt as a CIRCLE (HAMED's spec, 2026-12-06).
 *
 *  The old pill was a wide white bar: it covered sidebar links and the cashier
 *  invoice rows, tapping it did nothing, and its own text said "use the arrows
 *  to move the circle" though it was a bar. Now the floating mark is a 44px
 *  circle — the same orb as the big circle in the middle of the full-screen
 *  page (`VoiceCircle`), reacting to speech through the live level meter —
 *  so that text is finally true.
 *
 *  Dismiss (HAMED 2026-12-07): the idle circle carries a small × that hides
 *  it for this browser session (sessionStorage, so it is back on the next
 *  sign-in; sessionStorage survives a same-tab reload by design, which the
 *  UX pass read as "hidden forever"). Hiding never strands the owner: the
 *  dismissed circle leaves a slim restore tab hugging the end edge at
 *  mid-height ("إظهار زر الصوت"), and starting a call from anywhere — the
 *  "تحدّث معي" entry on /sales-assistant included — also clears the
 *  dismissal. The × only shows on the pure idle circle: never while a call
 *  runs (the panel ends it) and never over a reconnect or failure card
 *  (those carry their own ✕).
 *
 *  Default placement (UX pass part 2, finding 8): bottom-24, not the
 *  bottom-5 corner — the corner is where the assistant send button, the
 *  product save bar, report cards and the barcode actions live, and the
 *  idle circle sat on top of all of them. 96px clears those bottom bars.
 *  Horizontally the resting circle docks in the physical-right safe
 *  gutter (SAFE_GUTTER, live-review round 2): settings and dashboard
 *  reserve that strip in both languages, a drag follows the pointer but
 *  docks on release, and a saved position is restored into the gutter —
 *  so the idle circle never covers content at any scroll position. The
 *  clamp also keeps it in the bottom band, out of the page-title band.
 *
 *  Size (HAMED 2026-12-07): 44px — visibly smaller than the old 56px, still
 *  exactly the 44pt minimum touch target, so the circle stays comfortably
 *  tappable. `CIRCLE_SIZE` is the one number: the button and the drag clamp
 *  both read it.
 *
 *  Shape (HAMED 2026-12-07): no hard ring around the circle any more — the
 *  old `ring-2 ring-card` was a flat light border the big orb does not have.
 *  The orb's own glow is the edge now, blooming outside the circle, with the
 *  reactive halo ring from the shared fallback (see `orb/VoiceOrb.jsx`).
 *
 *  Layering (sweep item d, 2026-12-07): the widget's stacking follows its
 *  call state — idle it sits below the modal floor, live it stays above
 *  every modal (see IDLE_Z / LIVE_Z below). Before this, the circle was
 *  always z-[70], above every modal (z-50), so a click meant for the
 *  customer drawer — its close X, which the circle covered — landed on the
 *  idle circle and started a live mic call. There is no auto-start in the
 *  code; the defect was layering.
 *
 *  Behaviour (ChatGPT voice / Gemini Live pattern: one small reactive circle,
 *  a compact panel on tap, full-screen as the expanded view):
 *    - idle: the circle is visible on dashboard pages (the provider only
 *      mounts this component there, or while a call runs). Tapping it starts
 *      the call.
 *    - live: tapping the circle opens/closes a compact panel above it — live
 *      state, the single shared timer, the live transcript, mute / expand /
 *      end. The panel opens with the call.
 *    - drag: pointer-drag the circle to move it (touch included — the agent
 *      round's owed circle touch-drag check); arrow keys move it 12px
 *      (40px with Shift). A tap is a press that barely moves (<6px), so a
 *      drag never starts a call. The position is clamped inside the viewport
 *      and remembered in this browser only (localStorage), so the circle is
 *      where the owner left it next time. It is a position, never call state.
 *    - placement: the panel opens toward the viewport interior and the circle
 *      never moves when the panel opens or closes — see
 *      `floatingWidgetPlacement`. A left-anchored shrink-to-fit wrapper let
 *      the 288px panel spill past the right edge (live defect, 2026-12-07:
 *      the end button was not clickable) and shifted the circle half
 *      off-screen when the panel opened. Near the top of the viewport the
 *      panel opens DOWNWARD from the circle instead, so its top edge never
 *      runs past y = 0 (live defect, 2026-12-07).
 *    - reload: a full page load kills the WebRTC call — that cannot be fixed
 *      from here — so when a live call dies without an explicit end, the
 *      provider records it and the circle offers a visible reconnect instead
 *      of silently dropping the call.
 *    - failure: a call that fails to CONNECT leaves an error card above the
 *      circle — the reason (mic denied vs connection) plus a retry — instead
 *      of vanishing back to the idle circle in silence. A dropped live call
 *      keeps its own reconnect card; the two never show together.
 *
 *  The timer is single-source-of-truth: `elapsedSeconds` from the provider.
 *  The `liveSince` fallback below only exists for standalone use without the
 *  provider's timer; the app always passes the shared value.
 */

import React from "react";
import { createPortal } from "react-dom";
import { Mic, MicOff, PhoneOff, Maximize2 } from "lucide-react";
import { useVoice } from "./VoiceProvider";
import { formatElapsed } from "./inactivity";
import { transcriptView } from "./VoiceScreen";
import VoiceCircle from "./VoiceCircle";
import { useI18n, useT } from "@/lib/i18n";

const POSITION_KEY = "fihrist:voice-pill-pos";
export const CIRCLE_SIZE = 44;
/** The floating panel and the status cards are w-72: 288px of fixed width. */
export const PANEL_WIDTH = 288;
/** The dismiss × badge sticks out 8px past the circle's top-right corner
 *  (`-top-2 -right-2`, physical — the wrapper pins dir="ltr" so an RTL
 *  ancestor can never flip it). The clamp and the default right-6 inset
 *  reserve the overhang plus MARGIN, so the badge sits 16px clear of the
 *  visible edge and never under a classic scrollbar. */
export const BADGE_OVERHANG = 8;
/** The flex `gap-2` between the wrapper's children (panel / cards / circle). */
export const STACK_GAP = 8;
/** Maximum height of the live panel: p-3 (24) + header row (~20) +
 *  transcript mt-2 + max-h-32 (8 + 128) + controls mt-2 + h-8 (8 + 32) +
 *  border (2) = 222, rounded up. The transcript is capped, so the real panel
 *  can only be shorter — used for the open-up-or-down decision, where an
 *  over-estimate flips earlier, never later. */
export const PANEL_MAX_HEIGHT = 224;
/** Maximum height of one status card (reconnect / error / inactive prompt):
 *  py-2 (16) + tallest child (h-7 buttons, 28) + border (2) = 46, rounded up. */
export const CARD_MAX_HEIGHT = 48;

/** Where the floating widget sits, so the panel can never spill past the
 *  viewport edge and the circle never moves when the panel opens or closes
 *  (live defect, 2026-12-07: with the circle at the right edge the panel was
 *  clipped at the right edge and its end button was not clickable, and the
 *  circle itself sat half off-screen).
 *
 *  The old code positioned the wrapper by its LEFT edge (`left: pos.x`) with a
 *  shrink-to-fit width, and the 288px panel is `items-end`-aligned inside it —
 *  so with the circle at the right edge the panel's right edge landed up to
 *  ~236px past the viewport. The same widening shifted the circle: the wrapper
 *  grows toward 288px while its left edge stays at pos.x, so the right-aligned
 *  circle moves right by up to 244px when the panel opens.
 *
 *  The placement instead:
 *    - the circle's top-left is always `clampCirclePosition` — fully inside;
 *    - when a 288px card is showing (`wide`), the wrapper gets that width
 *      explicitly and is positioned so the whole panel fits: the panel opens
 *      toward the viewport interior — to the right of the circle unless that
 *      would run past the edge, in which case to the left — clamped to
 *      [MARGIN, viewport - PANEL_WIDTH - MARGIN];
 *    - when wide the wrapper is BOTTOM-anchored (its bottom edge is the
 *      circle's bottom edge), so the panel grows UPWARD from the circle and
 *      the circle never shifts down when the panel opens; idle keeps the
 *      existing top-anchored position;
 *    - EXCEPT near the top of the viewport: the stack grows upward past y = 0
 *      there (live defect, 2026-12-07: circle ~180px from the top, panel top
 *      above the screen), so the wrapper is TOP-anchored at the circle's top
 *      and the panel opens DOWNWARD instead — the circle never moves either
 *      way, only the stack's direction flips. `stackHeight` is the stack's
 *      height in px (cards + the gaps between them, not the gap to the
 *      circle); the caller supplies a maximum estimate, so a flip can happen
 *      earlier than strictly necessary, never later;
 *    - `circleAtRight` says whether the circle sits at the panel's physical
 *      right edge (panel opens left) or left edge (panel opens right). The
 *      component pins it with a physical auto-margin, not `items-end` — the
 *      widget is RTL, and `items-end` aligns to the inline end, which is the
 *      wrong side in one direction. A physical margin is the same in both.
 *
 *  Returns `{ left, top, bottom, width, circleAtRight, opensDown }`; exactly
 *  one of `top` / `bottom` is set. Pure, so the geometry is testable without
 *  a DOM.
 */
export function floatingWidgetPlacement({ pos, viewportWidth, viewportHeight, wide, stackHeight = 0 }) {
  const vw = viewportWidth ?? 0;
  const vh = viewportHeight ?? 0;
  const circle = clampCirclePosition(pos, vw, vh);
  if (!wide) {
    return {
      left: circle.x,
      top: circle.y,
      bottom: null,
      width: CIRCLE_SIZE,
      circleAtRight: false,
      opensDown: false,
    };
  }
  const opensLeft = circle.x + PANEL_WIDTH > vw - MARGIN;
  const width = PANEL_WIDTH;
  const rawLeft = opensLeft ? circle.x + CIRCLE_SIZE - width : circle.x;
  const left = Math.max(MARGIN, Math.min(rawLeft, Math.max(MARGIN, vw - width - MARGIN)));
  // Up when the stack fits above the circle, down when it fits below or when
  // below is roomier. In a viewport too short for either (under ~350px tall
  // for a full stack) the roomier side still wins and the far edge may
  // overflow — the transcript's own max-h-32 scroll bounds the damage.
  const stack = Math.max(0, stackHeight ?? 0);
  const upRoom = circle.y - STACK_GAP - MARGIN;
  const downRoom = vh - MARGIN - (circle.y + CIRCLE_SIZE + STACK_GAP);
  const opensDown = stack > upRoom && (stack <= downRoom || downRoom >= upRoom);
  if (opensDown) {
    return { left, top: circle.y, bottom: null, width, circleAtRight: opensLeft, opensDown: true };
  }
  return {
    left,
    top: null,
    bottom: vh - circle.y - CIRCLE_SIZE,
    width,
    circleAtRight: opensLeft,
    opensDown: false,
  };
}

/** Layering rule (sweep item d): the widget's stacking follows its call state.
 *  Idle it sits at z-40 — below the modal floor (every modal/drawer/dialog
 *  in the app is z-50+: Radix dialog/sheet/drawer/alert-dialog, the customer
 *  drawer, the Add Customer form, the hand-rolled post/composer dialogs) but
 *  above page chrome (the mobile sidebar/backdrop overlays are z-30) — so a
 *  click meant for a modal can never land on the idle circle and start a mic
 *  call by accident. Live it stays at z-[70], above every modal, so mute /
 *  expand / end stay reachable mid-call (a click on the circle while live
 *  only toggles the panel; it cannot start a call). Idle is ALWAYS below
 *  modal level, not only when a modal is open: no modal-open detection, no
 *  per-modal wiring, so any current or future modal is automatically safe.
 *  Raising the drawer instead was ruled out — it would hide live-call
 *  controls behind the drawer. */
const IDLE_Z = "z-40";
const LIVE_Z = "z-[70]";
const DRAG_TAP_SLOP = 6;
const MARGIN = 24;
/** Page-title gutter (Luna live finding 5, speed round 2): the idle circle
 *  covered page titles at the top-right. The default spot is bottom-24, so
 *  it only gets up there from a dragged/saved position — and the clamp
 *  allowed y=8, inside the 64px header / page-title band. The clamp now
 *  reserves this gutter at the top (64px band + MARGIN, which also keeps
 *  the dismiss badge, 8px above the circle, below the band), so no saved
 *  or dragged position can sit over a title. A viewport too short for the
 *  gutter keeps the circle on-screen instead (see clampCirclePosition). */
export const TITLE_GUTTER_TOP = 64 + 16;
/** Height of the bottom band the circle may occupy (see clamp). */
export const BOTTOM_BAND = 280;

/** Width of the content-safe gutter reserved at the PHYSICAL right edge
 *  (live-review round 2). The settings shell (redesign.css) and the
 *  dashboard main column (DashboardLayout) both reserve this strip at
 *  >=1024px (round 3; 1280 left zoomed/narrower windows uncovered), in BOTH languages: the old settings gutter was
 *  `padding-inline-start`, which is the right in Arabic but the LEFT in
 *  English — so the English staff table's Owner/Active/Name edge ran
 *  under the circle while a useless gutter sat on the other side, and
 *  the Arabic rail descriptions were crowded at 1366px. The circle's
 *  home is this gutter: content ends SAFE_GUTTER from the edge, the
 *  circle (44) + badge overhang (8) + edge margin (16) = 68 fits inside
 *  it with a >=16px gap to content and 16px clear of a classic
 *  scrollbar (the clamp already measures the visible viewport, which
 *  excludes the scrollbar). */
export const SAFE_GUTTER = 96;

/** Snap a resting circle into the content-safe zone: the right gutter,
 *  inside the bottom band. Applied when a drag ends, when a saved
 *  position is restored, on resize, and after a keyboard move — a
 *  persisted mid-content position (saved before this rule, or at a
 *  narrower window) can no longer sit over titles, table edges or rail
 *  descriptions at any scroll position, in either language. While the
 *  owner is actively dragging, the circle follows the pointer
 *  (clampCirclePosition only); it docks when released, the chat-head
 *  pattern. Vertical choice inside the band stays the owner's. */
export function snapCircleToSafeZone(pos, viewportWidth, viewportHeight) {
  // HAMED 2026-12-24: no reserved void strip beside content and no
  // overlap with the 248px sidebar. On desktop the idle circle docks
  // immediately right of the sidebar, over the page padding only.
  const clamped = clampCirclePosition(pos, viewportWidth, viewportHeight);
  return { x: (viewportWidth ?? 0) >= 1024 ? 284 : MARGIN, y: clamped.y };
}

/** Keep a dragged circle inside the viewport, so it can never hide off-screen.
 *  The right edge also reserves the dismiss × badge's overhang past the
 *  circle's top-end corner (BADGE_OVERHANG): without it the badge's right edge
 *  lands exactly on the viewport edge — under a classic scrollbar. The top
 *  edge reserves TITLE_GUTTER_TOP so the circle never covers a page title. */
export function clampCirclePosition(pos, viewportWidth, viewportHeight) {
  const maxX = Math.max(
    MARGIN,
    (viewportWidth ?? 0) - CIRCLE_SIZE - MARGIN - BADGE_OVERHANG,
  );
  const maxY = Math.max(MARGIN, (viewportHeight ?? 0) - CIRCLE_SIZE - MARGIN);
  // Live-review round 4: the title gutter only protected titles at
  // scroll 0. A saved/dragged position near the top-right then covered
  // every section title, search box and primary button that scrolled
  // under it (RTL text starts at the physical right, where the circle
  // sits), and at 125% scaling the badge read as clipped at the edge.
  // The circle now lives in the bottom band of the viewport — the
  // standard floating-widget zone — wherever it is dragged or restored
  // from; horizontal placement stays the owner's. Short viewports keep
  // the old title gutter so the circle never leaves the screen.
  const bottomBandTop = (viewportHeight ?? 0) - BOTTOM_BAND;
  const minY = Math.min(Math.max(TITLE_GUTTER_TOP, bottomBandTop), maxY);
  return {
    x: Math.max(MARGIN, Math.min(pos?.x ?? MARGIN, maxX)),
    y: Math.max(minY, Math.min(pos?.y ?? minY, maxY)),
  };
}

/** The VISIBLE viewport: `document.documentElement.clientWidth/Height`
 *  exclude a classic (Windows) scrollbar, `window.innerWidth/Height` include
 *  it. The widget must clamp to what the owner can see, so the dismiss badge
 *  never lands under the scrollbar at the right edge. Falls back to
 *  innerWidth/innerHeight when the client size is 0 (jsdom, or an overlay
 *  scrollbar where both are equal anyway). */
function viewportSize() {
  if (typeof window === "undefined") return { width: undefined, height: undefined };
  const doc = typeof document !== "undefined" ? document.documentElement : null;
  return {
    width: doc?.clientWidth || window.innerWidth,
    height: doc?.clientHeight || window.innerHeight,
  };
}

function readSavedPosition() {
  try {
    const raw = globalThis.localStorage?.getItem(POSITION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (Number.isFinite(parsed?.x) && Number.isFinite(parsed?.y)) return parsed;
  } catch {
    /* a stale value never blocks the call */
  }
  return null;
}

/** Inbox/channels are excepted from every general rule (HAMED
 *  2026-12-24): there the circle keeps its exact previous placement. */
export function isInboxPath(pathname = "") {
  return ["/inbox", "/instagram", "/facebook"].some(
    (base) => pathname === base || pathname.startsWith(`${base}/`),
  );
}

/** Products rollback (HAMED 2026-12-25): the page returns to its
 *  pre-void-fix state, legacy floating circle included; the sidebar
 *  dock stays scoped to the other (approved) pages. */
export function isLegacyOrbPath(pathname = "") {
  return isInboxPath(pathname) || pathname === "/cashier/products";
}

/** Resting position: inbox keeps free placement (clamp only); elsewhere
 *  the gutter snap applies until the sidebar dock takes over. */
function settlePosition(pos, viewport) {
  if (typeof window !== "undefined" && isLegacyOrbPath(window.location.pathname)) {
    return clampCirclePosition(pos, viewport.width, viewport.height);
  }
  return snapCircleToSafeZone(pos, viewport.width, viewport.height);
}

export default function FloatingVoiceCall() {
  const t = useT();
  const { lang } = useI18n();
  const voice = useVoice();
  // A saved position is restored INTO the safe zone, never verbatim:
  // one saved mid-content (or at another window size/language) would
  // otherwise cover content at every scroll position.
  const [pos, setPos] = React.useState(() => {
    const saved = readSavedPosition();
    if (!saved) return null;
    const viewport = viewportSize();
    // Inbox/channels are excepted: there the circle keeps its exact
    // previous free placement (clamped only), never the gutter snap.
    return settlePosition(saved, viewport);
  });
  // The panel opens with the call, so the timer, transcript and controls are
  // visible without hunting for them; tapping the circle toggles it.
  const [panelOpen, setPanelOpen] = React.useState(() => Boolean(voice.calling));
  // Docked home (HAMED 2026-12-24): on desktop the circle lives in
  // the reserved slot at the bottom of the left sidebar
  // (VoiceOrbDock) — portalled into it, so it can never float over
  // page content. Below lg the sidebar is a closed drawer, so the
  // circle collapses to a slim tab hugging the physical left edge.
  // Inbox/channels keep the legacy placement untouched.
  const [dockMount, setDockMount] = React.useState(null);
  React.useEffect(() => {
    if (typeof document === "undefined") return undefined;
    let queued = false;
    const dockRef = { current: null };
    const find = () => {
      queued = false;
      const el = document.querySelector("[data-voice-orb-mount]");
      dockRef.current = el;
      setDockMount((current) => (current === el ? current : el));
    };
    find();
    // Whole-body subtree observer: every DOM change anywhere (typing,
    // list renders, toasts) used to run a querySelector synchronously.
    // Coalesce bursts into one check per frame, and skip entirely
    // while the current dock mount is still connected.
    const observer = new MutationObserver(() => {
      if (queued) return;
      if (dockRef.current?.isConnected) return;
      queued = true;
      requestAnimationFrame(find);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);
  const pathname = typeof window !== "undefined" ? window.location.pathname : "";
  const inboxPath = isLegacyOrbPath(pathname);
  const viewportWidthNow = typeof window !== "undefined" ? viewportSize().width : undefined;
  const docked = Boolean(dockMount) && !inboxPath && (viewportWidthNow ?? 0) >= 1024;
  const tabMode = !inboxPath && (viewportWidthNow ?? 0) < 1024;
  const [fallbackElapsed, setFallbackElapsed] = React.useState(0);
  const dragRef = React.useRef(null);
  const draggedRef = React.useRef(false);
  // A narrower window must re-clamp the saved position: without this the
  // inline style from a wider window would leave the circle half off-screen
  // until the next render for another reason.
  const [, bump] = React.useReducer((count) => count + 1, 0);
  React.useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const onResize = () => {
      // Widening the window must not strand a docked circle mid-content:
      // re-snap the resting position into the (moved) safe zone.
      if (!dragRef.current) {
        const viewport = viewportSize();
        setPos((current) =>
          current ? settlePosition(current, viewport) : current,
        );
      }
      bump();
    };
    window.addEventListener("resize", onResize);
    window.visualViewport?.addEventListener("resize", onResize);
    return () => { window.removeEventListener("resize", onResize); window.visualViewport?.removeEventListener("resize", onResize); };
  }, []);

  // Live-review round 4: the panel used to auto-open on every call
  // start, covering the page's search/filters with an opaque card —
  // the owner who started a floating call to keep working lost the
  // top of the page. The live circle alone shows the call; tapping it
  // opens the panel, and the panel's labelled full-screen button
  // opens the VoiceScreen deck.
  React.useEffect(() => {
    if (!voice.calling) setPanelOpen(false);
  }, [voice.calling]);

  // Standalone fallback only: the app always passes the provider's shared
  // timer (elapsedSeconds); without it, derive from liveSince like before.
  React.useEffect(() => {
    if (voice.elapsedSeconds != null || !voice.liveSince) {
      setFallbackElapsed(0);
      return undefined;
    }
    const tick = () => setFallbackElapsed(Math.floor((Date.now() - voice.liveSince) / 1000));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [voice.elapsedSeconds, voice.liveSince]);

  const elapsed = voice.elapsedSeconds ?? fallbackElapsed;

  const savePosition = (next) => {
    try {
      globalThis.localStorage?.setItem(POSITION_KEY, JSON.stringify(next));
    } catch {
      /* the circle still moves; the position just is not remembered */
    }
  };

  const onPointerDown = (e) => {
    if (docked || tabMode) return;
    if (e.button !== undefined && e.button !== 0) return;
    draggedRef.current = false;
    // The starting rect is captured ONCE, here: re-reading it on every move
    // would apply the whole drag distance to the already-moved circle and
    // the circle would run away from the pointer.
    const rect = e.currentTarget.getBoundingClientRect();
    dragRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      x: pos?.x ?? rect.left,
      y: pos?.y ?? rect.top,
    };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e) => {
    const d = dragRef.current;
    if (!d) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (!draggedRef.current && Math.abs(dx) < DRAG_TAP_SLOP && Math.abs(dy) < DRAG_TAP_SLOP) return;
    draggedRef.current = true;
    const viewport = viewportSize();
    setPos(
      clampCirclePosition({ x: d.x + dx, y: d.y + dy }, viewport.width, viewport.height),
    );
  };
  const onPointerUp = (e) => {
    if (!dragRef.current) return;
    dragRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (!draggedRef.current) return;
    // Dock on release: the drag itself follows the pointer anywhere in
    // the bottom band, but the resting circle lives in the safe gutter
    // so it never covers content once the owner lets go.
    const viewport = viewportSize();
    setPos((current) => {
      if (!current) return current;
      const docked = settlePosition(current, viewport);
      savePosition(docked);
      return docked;
    });
  };

  // A tap activates; a drag never does (the click after a drag is swallowed).
  const onCircleClick = () => {
    if (draggedRef.current) {
      draggedRef.current = false;
      return;
    }
    if (voice.calling) {
      setPanelOpen((current) => !current);
      return;
    }
    if (voice.interruptedCall) {
      voice.reconnectCall?.();
      return;
    }
    voice.toggleCall();
  };

  // Keyboard move: a pointer-only circle strands keyboard users. Arrow keys
  // move it 12px (40px with Shift), from wherever it is now — the default
  // spot is the CSS bottom/end corner, so the current rect is the starting
  // point. Enter/Space activate through the native button click.
  const onKeyDown = (e) => {
    if (docked || tabMode) return;
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    const step = e.shiftKey ? 40 : 12;
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
    const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
    const viewport = viewportSize();
    setPos(settlePosition({ x: (pos?.x ?? rect.left) + dx, y: (pos?.y ?? rect.top) + dy }, viewport));
  };

  const stateText =
    voice.callState === "live"
      ? t("voice.floating.listening")
      : voice.callError || t("voice.floating.connecting");

  const lines = transcriptView(voice.transcript ?? []);
  const transcriptRef = React.useRef(null);
  React.useEffect(() => {
    const el = transcriptRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines.length, voice.interim]);
  const contentDir = lang === "ar" ? "rtl" : "ltr";

  // Whether a 288px card is showing: the live panel or one of the status
  // cards. The wrapper is exactly that wide then, so the panel can never
  // spill past the viewport edge (see floatingWidgetPlacement). The stack's
  // MAXIMUM height drives the open-up-or-down decision: the transcript is
  // capped at max-h-32, so the real stack can only be shorter — a flip can
  // happen earlier than strictly necessary, never later.
  const stackCardHeights = [
    voice.inactivePrompt && voice.calling ? CARD_MAX_HEIGHT : 0,
    !voice.calling && voice.interruptedCall ? CARD_MAX_HEIGHT : 0,
    !voice.calling && voice.callFailure && !voice.interruptedCall ? CARD_MAX_HEIGHT : 0,
    voice.calling && panelOpen ? PANEL_MAX_HEIGHT : 0,
  ].filter((h) => h > 0);
  const stackHeight =
    stackCardHeights.reduce((sum, h) => sum + h, 0) +
    (stackCardHeights.length > 1 ? STACK_GAP * (stackCardHeights.length - 1) : 0);
  const wide = stackCardHeights.length > 0;

  const viewport = typeof window !== "undefined" ? viewportSize() : null;
  const placement =
    !docked && !tabMode && pos && viewport
      ? floatingWidgetPlacement({
          pos,
          viewportWidth: viewport.width,
          viewportHeight: viewport.height,
          wide,
          stackHeight,
        })
      : null;

  const style = placement
    ? {
        left: `${placement.left}px`,
        width: `${placement.width}px`,
        ...(placement.top != null ? { top: `${placement.top}px` } : {}),
        ...(placement.bottom != null ? { bottom: `${placement.bottom}px` } : {}),
      }
    : undefined;

  // A physical auto-margin, not `items-end`: it pins the circle to the panel
  // edge it was dragged to, in either direction (the widget is RTL, and
  // `items-end` aligns to the inline end). Without a dragged position there
  // is nothing to pin — the default bottom/end corner keeps its own layout.
  const circleStyle = placement
    ? placement.circleAtRight
      ? { marginLeft: "auto" }
      : { marginRight: "auto" }
    : undefined;

  // Dismissed and idle: no circle, no cards — but never nothing. A slim
  // restore tab hugs the end edge at mid-height, away from the bottom
  // primary actions the owner dismissed the circle to uncover, so bringing
  // it back is discoverable without starting a call or signing in again.
  // A live call always re-shows the circle (the provider clears the
  // dismissal when a call starts), so this branch can only be idle.
  // Placed after every hook.
  if (voice.circleDismissed && !voice.calling) {
    const restore = (
      <button
        type="button"
        data-testid="floating-voice-restore"
        onClick={() => voice.restoreCircle?.()}
        aria-label={t("voice.floating.showCircle", "إظهار زر الصوت")}
        title={t("voice.floating.showCircle", "إظهار زر الصوت")}
        className={
          docked
            ? `grid h-11 w-11 place-items-center rounded-full border border-dashed border-border bg-card text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary`
            : tabMode
              ? `fixed left-0 bottom-24 ${IDLE_Z} grid h-11 w-7 place-items-center rounded-r-full border border-l-0 border-border bg-card text-muted-foreground shadow-lg transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary`
              : `fixed left-0 top-1/2 lg:left-[248px] ${IDLE_Z} grid h-11 w-7 -translate-y-1/2 place-items-center rounded-r-full border border-l-0 border-border bg-card text-muted-foreground shadow-lg transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary`
        }
      >
        <Mic className="h-4 w-4" aria-hidden="true" />
      </button>
    );
    if (typeof document === "undefined") return restore;
    return createPortal(restore, docked ? dockMount : document.body);
  }

  const tree = (
    <div
      data-testid="floating-voice-call"
      // Physical geometry, always: the safe gutter is the physical right
      // in both languages, so the wrapper's direction is pinned LTR and
      // every offset below is physical (right-6, -right-2). The cards
      // inside carry the content language's own dir. Without this, an
      // RTL ancestor flipped `end-*` to the left — over the sidebar —
      // and the badge to the circle's other corner.
      dir="ltr"
      style={style}
      // A dragged circle is positioned by its inline left/top alone: keeping
      // the default bottom/end classes too would over-constrain the fixed box
      // (left AND inline-end), stretch the wrapper, and pin the circle to the
      // wrapper's end edge — so a horizontal drag would visibly do nothing.
      className={
        docked
          ? `relative h-11 w-11 ${voice.calling ? LIVE_Z : IDLE_Z}`
          : tabMode
            ? `fixed left-0 bottom-24 ${voice.calling ? LIVE_Z : IDLE_Z} flex touch-none select-none flex-col items-start gap-2`
            : `fixed ${voice.calling ? LIVE_Z : IDLE_Z} flex touch-none select-none flex-col items-end gap-2 ${
                placement?.opensDown ? "flex-col-reverse " : ""
              }${pos ? "" : "bottom-5 left-4 lg:left-[284px]"}`
      }
    >
      {voice.inactivePrompt && voice.calling ? (
        <div
          data-testid="floating-voice-inactive"
          dir={contentDir}
          className={`flex w-72 items-center gap-2 rounded-2xl border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-2 text-[12.5px] shadow-lg ${(docked || tabMode) ? "absolute bottom-[52px] left-0 z-10" : ""}`}
        >
          <span className="min-w-0 flex-1">{t("voice.floating.stillThere")}</span>
          <button
            type="button"
            onClick={() => voice.clearInactivePrompt()}
            className="shrink-0 rounded-lg bg-primary px-2.5 py-1 text-[12px] font-medium text-primary-foreground"
          >
            {t("voice.floating.imHere")}
          </button>
        </div>
      ) : null}
      {!voice.calling && voice.interruptedCall ? (
        <div
          data-testid="floating-voice-reconnect"
          dir={contentDir}
          role="status"
          className={`flex w-72 items-center gap-2 rounded-2xl border border-border rounded-2xl border border-border bg-card shadow-card px-3 py-2 text-[12.5px] shadow-lg ${(docked || tabMode) ? "absolute bottom-[52px] left-0 z-10" : ""}`}
        >
          <span className="min-w-0 flex-1">
            {t(
              "voice.floating.reconnectNote",
              "انقطعت المكالمة بسبب تحديث الصفحة — اضغط لإعادة الاتصال.",
            )}
          </span>
          <button
            type="button"
            data-testid="floating-voice-reconnect-button"
            onClick={() => voice.reconnectCall?.()}
            className="shrink-0 rounded-lg bg-primary px-2.5 py-1 text-[12px] font-medium text-primary-foreground"
          >
            {t("voice.floating.reconnect", "إعادة الاتصال")}
          </button>
          <button
            type="button"
            data-testid="floating-voice-reconnect-dismiss"
            onClick={() => voice.dismissInterruptedCall?.()}
            aria-label={t("voice.floating.dismiss", "تجاهل")}
            title={t("voice.floating.dismiss", "تجاهل")}
            className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-muted-foreground hover:bg-surface hover:text-foreground"
          >
            ✕
          </button>
        </div>
      ) : null}
      {!voice.calling && voice.callFailure && !voice.interruptedCall ? (
        <div
          data-testid="floating-voice-error"
          dir={contentDir}
          role="alert"
          className={`flex w-72 items-center gap-2 rounded-2xl border border-destructive/40 rounded-2xl border border-border bg-card shadow-card px-3 py-2 text-[12.5px] shadow-lg ${(docked || tabMode) ? "absolute bottom-[52px] left-0 z-10" : ""}`}
        >
          <span className="min-w-0 flex-1 text-destructive">{voice.callFailure.message}</span>
          <button
            type="button"
            data-testid="floating-voice-retry"
            onClick={() => voice.toggleCall?.()}
            className="shrink-0 rounded-lg bg-primary px-2.5 py-1 text-[12px] font-medium text-primary-foreground"
          >
            {t("voice.floating.retry", "حاول مرة أخرى")}
          </button>
          <button
            type="button"
            data-testid="floating-voice-error-dismiss"
            onClick={() => voice.dismissCallFailure?.()}
            aria-label={t("voice.floating.dismiss", "تجاهل")}
            title={t("voice.floating.dismiss", "تجاهل")}
            className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-muted-foreground hover:bg-surface hover:text-foreground"
          >
            ✕
          </button>
        </div>
      ) : null}
      {voice.calling && panelOpen ? (
        <div
          data-testid="floating-voice-panel"
          dir={contentDir}
          className={`w-72 rounded-2xl border border-border bg-card/95 p-3 shadow-lg backdrop-blur ${(docked || tabMode) ? "absolute bottom-[52px] left-0 z-10" : ""}`}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0 truncate text-[12.5px] font-medium">{stateText}</span>
            <span
              data-testid="floating-voice-timer"
              className="shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums"
            >
              {formatElapsed(elapsed)}
            </span>
          </div>
          {lines.length || voice.interim ? (
            <ul
              ref={transcriptRef}
              data-testid="floating-voice-transcript"
              aria-live="polite"
              aria-relevant="additions text"
              className="mt-2 max-h-32 space-y-1 overflow-y-auto text-[12.5px] leading-relaxed"
            >
              {lines.map((line, index) => (
                <li
                  key={`${index}-${line.role}`}
                  data-testid={`floating-voice-line-${line.role}`}
                  className={line.role === "assistant" ? "text-foreground" : "text-muted-foreground"}
                >
                  {line.text}
                </li>
              ))}
              {voice.interim ? (
                <li data-testid="floating-voice-interim" className="text-muted-foreground/70">
                  {voice.interim.text}
                </li>
              ) : null}
            </ul>
          ) : null}
          <div className="mt-2 flex items-center gap-0.5">
            <button
              type="button"
              data-testid="floating-voice-mute"
              onClick={() => voice.toggleMute()}
              aria-pressed={voice.muted}
              aria-label={voice.muted ? t("voice.floating.unmute") : t("voice.floating.mute")}
              title={voice.muted ? t("voice.floating.unmute") : t("voice.floating.mute")}
              className={`grid h-10 w-10 place-items-center rounded-full transition-colors ${
                voice.muted
                  ? "bg-destructive/15 text-destructive"
                  : "text-muted-foreground hover:bg-surface hover:text-foreground"
              }`}
            >
              {voice.muted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
            </button>
            <button
              type="button"
              data-testid="floating-voice-expand"
              onClick={() => voice.setExpanded(true)}
              aria-label={t("voice.floating.expand")}
              title={t("voice.floating.expand")}
              className="flex h-10 items-center gap-1.5 rounded-full px-2.5 text-[12px] font-medium text-muted-foreground transition-colors hover:bg-surface hover:text-foreground"
            >
              <Maximize2 className="h-4 w-4" />
              {t("voice.floating.expandFull", "ملء الشاشة")}
            </button>
            <button
              type="button"
              data-testid="floating-voice-end"
              onClick={() => voice.endCall()}
              aria-label={t("voice.end", "إنهاء المكالمة")}
              title={t("voice.end", "إنهاء المكالمة")}
              className="grid h-10 w-10 place-items-center rounded-full bg-destructive/15 text-destructive transition-colors hover:bg-destructive/25"
            >
              <PhoneOff className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}
      <div className="relative shrink-0" style={circleStyle}>
        {!tabMode && !voice.calling && !voice.interruptedCall && !voice.callFailure ? (
          <button
            type="button"
            data-testid="floating-voice-circle-dismiss"
            onClick={() => voice.dismissCircle?.()}
            aria-label={t("voice.floating.hideCircle", "إخفاء الدائرة")}
            title={t("voice.floating.hideCircle", "إخفاء الدائرة")}
            // Hit area expands outward (top/end) only: a uniform -inset expansion
            // covered the circle's centre, so tapping/dragging the circle hit dismiss.
            // 24px badge + 20px outward on each of those two sides = a real 44x44
            // target whose inner edges (x=24, y=20) still stop short of the centre.
            className="absolute -top-1 -right-1 z-10 grid h-6 w-6 after:absolute after:-top-5 after:-right-5 after:bottom-0 after:left-0 after:content-[''] place-items-center rounded-full border border-border bg-card text-[11px] text-muted-foreground shadow hover:bg-surface hover:text-foreground"
          >
            ✕
          </button>
        ) : null}
        <button
          type="button"
          data-testid="floating-voice-circle"
          tabIndex={0}
          aria-label={
            voice.calling
              ? t("voice.floating.pillLabel")
              : t("voice.floating.startCall", "ابدأ مكالمة صوتية")
          }
          title={
            voice.calling
              ? t("voice.floating.pillLabel")
              : t("voice.floating.startCall", "ابدأ مكالمة صوتية")
          }
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onKeyDown={onKeyDown}
          onClick={onCircleClick}
          className={
            tabMode
              ? "grid h-11 w-7 shrink-0 touch-none place-items-center overflow-hidden rounded-r-full border border-l-0 border-border bg-card shadow-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              : "grid h-11 w-11 shrink-0 touch-none place-items-center rounded-full shadow-lg transition-transform hover:scale-105 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          }
        >
          <VoiceCircle state={voice.calling ? voice.callState : "idle"} meter={voice.meter} />
        </button>
      </div>
    </div>
  );

  if (typeof document === "undefined") return tree;
  return createPortal(tree, docked ? dockMount : document.body);
}
