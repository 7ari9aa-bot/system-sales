/** The floating call pill: the call collapsed to a movable circle, Gemini
 *  Chat-Heads style. It renders at the app root (from VoiceProvider), so it stays
 *  on screen on every dashboard page while a call runs.
 *
 *  Drag the pill itself to move it; the buttons are mute, expand (opens the
 *  full-screen VoiceScreen as the EXPANDED view) and End. The pill always shows
 *  the live state — "Listening · mm:ss" — so a background call is findable.
 *
 *  The inactivity prompt appears here too: after 60s of silence in either
 *  direction the pill asks "are you still there?"; speaking answers it, and the
 *  call ends itself 30s later if nobody does.
 *
 *  Position is kept in this browser only (localStorage), so the pill is where the
 *  owner left it next time. It is a position, never call state.
 */

import React from "react";
import { createPortal } from "react-dom";
import { AudioLines, Maximize2, Mic, MicOff, PhoneOff } from "lucide-react";
import { useVoice } from "./VoiceProvider";
import { formatElapsed } from "./inactivity";
import { useT } from "@/lib/i18n";

const POSITION_KEY = "fihrist:voice-pill-pos";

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
  const [elapsed, setElapsed] = React.useState(() =>
    voice.liveSince ? Math.floor((Date.now() - voice.liveSince) / 1000) : 0,
  );
  const dragRef = React.useRef(null);

  React.useEffect(() => {
    if (!voice.liveSince) {
      setElapsed(0);
      return undefined;
    }
    const tick = () => setElapsed(Math.floor((Date.now() - voice.liveSince) / 1000));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [voice.liveSince]);

  const onPointerDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    if (e.target.closest("button")) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragRef.current = { startX: e.clientX, startY: e.clientY, x: pos?.x ?? null, y: pos?.y ?? null };
  };
  const onPointerMove = (e) => {
    const d = dragRef.current;
    if (!d) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const startX = d.x ?? rect.left;
    const startY = d.y ?? rect.top;
    setPos({ x: startX + (e.clientX - d.startX), y: startY + (e.clientY - d.startY) });
  };
  const onPointerUp = (e) => {
    if (!dragRef.current) return;
    dragRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setPos((current) => {
      if (!current) return current;
      try {
        globalThis.localStorage?.setItem(POSITION_KEY, JSON.stringify(current));
      } catch {
        /* the pill still moves; the position just is not remembered */
      }
      return current;
    });
  };

  // Keyboard move: a pointer-only pill strands keyboard users. Arrow keys move
  // it 12px (40px with Shift), from wherever it is now — the default spot is
  // the CSS bottom/end corner, so the current rect is the starting point.
  const onKeyDown = (e) => {
    if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    const step = e.shiftKey ? 40 : 12;
    const rect = e.currentTarget.getBoundingClientRect();
    const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
    const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
    setPos({ x: (pos?.x ?? rect.left) + dx, y: (pos?.y ?? rect.top) + dy });
  };

  const stateText =
    voice.callState === "live"
      ? t("voice.floating.listening")
      : voice.callError || t("voice.floating.connecting");

  const style = pos
    ? { left: `${Math.max(8, Math.min(pos.x, window.innerWidth - 120))}px`, top: `${Math.max(8, Math.min(pos.y, window.innerHeight - 80))}px` }
    : undefined;

  const tree = (
    <div
      data-testid="floating-voice-call"
      role="status"
      aria-live="polite"
      aria-label={t("voice.floating.pillLabel")}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onKeyDown={onKeyDown}
      style={style}
      className="fixed bottom-5 end-5 z-[70] flex touch-none select-none flex-col gap-1.5"
    >
      {voice.inactivePrompt ? (
        <div
          data-testid="floating-voice-inactive"
          className="flex items-center gap-2 rounded-2xl border border-border bg-card px-3 py-2 text-[12.5px] shadow-lg"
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
      <div className="flex items-center gap-2 rounded-full border border-border bg-card/95 py-1.5 pe-1.5 ps-3 shadow-lg backdrop-blur">
        <span className="relative grid h-9 w-9 shrink-0 place-items-center rounded-full bg-primary/10 text-primary">
          <AudioLines className="h-4 w-4" />
          {voice.callState === "live" ? (
            <span className="absolute -end-0.5 -top-0.5 h-2.5 w-2.5 rounded-full bg-success ring-2 ring-card" />
          ) : null}
        </span>
        <span className="min-w-0 text-[12.5px] font-medium leading-tight">
          <span className="block truncate">{stateText}</span>
          <span className="block font-mono text-[11px] text-muted-foreground tabular-nums">
            {formatElapsed(elapsed)}
          </span>
        </span>
        <span className="flex items-center gap-0.5">
          <button
            type="button"
            data-testid="floating-voice-mute"
            onClick={() => voice.toggleMute()}
            aria-pressed={voice.muted}
            aria-label={voice.muted ? t("voice.floating.unmute") : t("voice.floating.mute")}
            title={voice.muted ? t("voice.floating.unmute") : t("voice.floating.mute")}
            className={`grid h-8 w-8 place-items-center rounded-full transition-colors ${
              voice.muted ? "bg-destructive/15 text-destructive" : "text-muted-foreground hover:bg-surface hover:text-foreground"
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
        </span>
      </div>
    </div>
  );

  if (typeof document === "undefined") return tree;
  return createPortal(tree, document.body);
}
