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
 *  sign-in). Hiding never strands the owner: starting a call from anywhere —
 *  the "تحدّث معي" entry on /sales-assistant included — clears the dismissal
 *  and the circle is back, live. The × only shows on the pure idle circle:
 *  never while a call runs (the panel ends it) and never over a reconnect or
 *  failure card (those carry their own ✕).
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
import { useT } from "@/lib/i18n";

const POSITION_KEY = "fihrist:voice-pill-pos";
export const CIRCLE_SIZE = 44;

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
const MARGIN = 8;

/** Keep a dragged circle inside the viewport, so it can never hide off-screen. */
export function clampCirclePosition(pos, viewportWidth, viewportHeight) {
  const maxX = Math.max(MARGIN, (viewportWidth ?? 0) - CIRCLE_SIZE - MARGIN);
  const maxY = Math.max(MARGIN, (viewportHeight ?? 0) - CIRCLE_SIZE - MARGIN);
  return {
    x: Math.max(MARGIN, Math.min(pos?.x ?? MARGIN, maxX)),
    y: Math.max(MARGIN, Math.min(pos?.y ?? MARGIN, maxY)),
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

export default function FloatingVoiceCall() {
  const t = useT();
  const voice = useVoice();
  const [pos, setPos] = React.useState(() => readSavedPosition());
  // The panel opens with the call, so the timer, transcript and controls are
  // visible without hunting for them; tapping the circle toggles it.
  const [panelOpen, setPanelOpen] = React.useState(() => Boolean(voice.calling));
  const [fallbackElapsed, setFallbackElapsed] = React.useState(0);
  const dragRef = React.useRef(null);
  const draggedRef = React.useRef(false);

  React.useEffect(() => {
    setPanelOpen(Boolean(voice.calling));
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
    setPos(
      clampCirclePosition(
        { x: d.x + dx, y: d.y + dy },
        typeof window !== "undefined" ? window.innerWidth : undefined,
        typeof window !== "undefined" ? window.innerHeight : undefined,
      ),
    );
  };
  const onPointerUp = (e) => {
    if (!dragRef.current) return;
    dragRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    if (!draggedRef.current) return;
    setPos((current) => {
      if (current) savePosition(current);
      return current;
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
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    const step = e.shiftKey ? 40 : 12;
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
    const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
    setPos(
      clampCirclePosition(
        { x: (pos?.x ?? rect.left) + dx, y: (pos?.y ?? rect.top) + dy },
        typeof window !== "undefined" ? window.innerWidth : undefined,
        typeof window !== "undefined" ? window.innerHeight : undefined,
      ),
    );
  };

  const stateText =
    voice.callState === "live"
      ? t("voice.floating.listening")
      : voice.callError || t("voice.floating.connecting");

  const lines = transcriptView(voice.transcript ?? []);

  const style =
    pos && typeof window !== "undefined"
      ? (() => {
          const clamped = clampCirclePosition(pos, window.innerWidth, window.innerHeight);
          return { left: `${clamped.x}px`, top: `${clamped.y}px` };
        })()
      : undefined;

  // Dismissed and idle: the widget is gone entirely — no circle, no cards.
  // A live call always re-shows it (the provider clears the dismissal when a
  // call starts), so this branch can only be idle. Placed after every hook.
  if (voice.circleDismissed && !voice.calling) return null;

  const tree = (
    <div
      data-testid="floating-voice-call"
      style={style}
      // A dragged circle is positioned by its inline left/top alone: keeping
      // the default bottom/end classes too would over-constrain the fixed box
      // (left AND inline-end), stretch the wrapper, and pin the circle to the
      // wrapper's end edge — so a horizontal drag would visibly do nothing.
      className={`fixed ${voice.calling ? LIVE_Z : IDLE_Z} flex touch-none select-none flex-col items-end gap-2 ${
        pos ? "" : "bottom-5 end-5"
      }`}
    >
      {voice.inactivePrompt && voice.calling ? (
        <div
          data-testid="floating-voice-inactive"
          className="flex w-72 items-center gap-2 rounded-2xl border border-border bg-card px-3 py-2 text-[12.5px] shadow-lg"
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
          role="status"
          className="flex w-72 items-center gap-2 rounded-2xl border border-border bg-card px-3 py-2 text-[12.5px] shadow-lg"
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
          role="alert"
          className="flex w-72 items-center gap-2 rounded-2xl border border-destructive/40 bg-card px-3 py-2 text-[12.5px] shadow-lg"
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
          className="w-72 rounded-2xl border border-border bg-card/95 p-3 shadow-lg backdrop-blur"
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
              className={`grid h-8 w-8 place-items-center rounded-full transition-colors ${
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
              className="grid h-8 w-8 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-surface hover:text-foreground"
            >
              <Maximize2 className="h-4 w-4" />
            </button>
            <button
              type="button"
              data-testid="floating-voice-end"
              onClick={() => voice.endCall()}
              aria-label={t("voice.end", "إنهاء المكالمة")}
              title={t("voice.end", "إنهاء المكالمة")}
              className="grid h-8 w-8 place-items-center rounded-full bg-destructive/15 text-destructive transition-colors hover:bg-destructive/25"
            >
              <PhoneOff className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}
      <div className="relative shrink-0">
        {!voice.calling && !voice.interruptedCall && !voice.callFailure ? (
          <button
            type="button"
            data-testid="floating-voice-circle-dismiss"
            onClick={() => voice.dismissCircle?.()}
            aria-label={t("voice.floating.hideCircle", "إخفاء الدائرة")}
            title={t("voice.floating.hideCircle", "إخفاء الدائرة")}
            className="absolute -top-2 -end-2 z-10 grid h-6 w-6 place-items-center rounded-full border border-border bg-card text-[11px] text-muted-foreground shadow hover:bg-surface hover:text-foreground"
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
          className="grid h-11 w-11 shrink-0 touch-none place-items-center rounded-full shadow-lg transition-transform hover:scale-105 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          <VoiceCircle state={voice.calling ? voice.callState : "idle"} meter={voice.meter} />
        </button>
      </div>
    </div>
  );

  if (typeof document === "undefined") return tree;
  return createPortal(tree, document.body);
}
