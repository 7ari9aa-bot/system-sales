/** شاشة المكالمة: دايرة في النص، خلفية متحركة، ومفيش أي حاجة تانية تشتّت.
 *
 *  الشاشة عرض بس: الحالة والمكالمة نفسها في الكومبوزر. عشان كده بتتست من غير مايك
 *  ولا WebRTC — بنتأكد إنها بتظهر وبتنادي على الإجراءات الصح.
 */
import React from "react";
import { createPortal } from "react-dom";
import { ChevronDown, Mic, MicOff } from "lucide-react";

import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import VoiceStage from "./agent/VoiceStage";
const VisualDecks = React.lazy(() => import("./visual/VisualDecks"));
import { prefersReducedMotion } from "./orb/VoiceOrb";
import { SCENE_PALETTE } from "./orb/palette";

// Lazy: this screen is in the initial bundle (63-byte margin); chart code is not.
const VoiceChart = React.lazy(() => import("./VoiceChart"));

// خلفية الشاشة تدرّج من توكنز theme.css بعد التحويل (skyTop = خطوة نغمية واحدة فوق
// الخلفية، skyBottom = الخلفية نفسها) — مش درجتين مكتوبين بالإيد.
const SCREEN_BACKGROUND = `linear-gradient(180deg, ${SCENE_PALETTE.skyTop} 0%, ${SCENE_PALETTE.skyBottom} 100%)`;

function useElapsed(active) {
  const [seconds, setSeconds] = React.useState(0);
  const layerRef = React.useRef(null);
  React.useEffect(() => {
    if (!active) {
      setSeconds(0);
      return undefined;
    }
    const started = Date.now();
    const timer = setInterval(
      () => setSeconds(Math.floor((Date.now() - started) / 1000)),
      1000,
    );
    return () => clearInterval(timer);
  }, [active]);
  return seconds;
}

const FAILED_STATES = [
  "refused",
  "unavailable",
  "not_found",
  "failed",
  "closed",
  // المكالمة اللي وقعت وسط الكلام: الشاشة كانت بتقول "تعذّر بدء المكالمة" وهي كانت شغالة.
  "dropped",
];

/** الحالة زي ما بتتعرض: النص، وهل القاطع مسموح، وهل هي حالة فشل. */
export function screenView({
  state = "opening",
  message = "",
  labels = {},
} = {}) {
  // الفشل له نصّه: الشاشة كانت بتفضل تقول "جارٍ تهيئة الميكروفون…" حتى بعد ما المكالمة تسقط.
  const fallback =
    state === "live"
      ? (labels.live ?? "أنت تتحدث الآن")
      : state === "dropped"
        ? (labels.dropped ?? "انقطعت المكالمة قبل أن تنتهي. اضغط الاتصال مرة أخرى لتكمل.")
        : FAILED_STATES.includes(state)
          ? (labels.failed ?? "تعذّر بدء المكالمة")
          : (labels.opening ?? "جارٍ تهيئة الميكروفون…");
  return {
    text: message || fallback,
    failed: FAILED_STATES.includes(state),
    canInterrupt: state === "live",
  };
}

/** آخر سطور المكالمة اللي تتعرض على الشاشة.
 *
 *  الشاشة كانت كرة بتتنور وبس: المتصل بيتكلم ويسمع إجابة ومش شايف المساعد فهم إيه.
 *  آخر أربع سطور كفاية للسياق، والقديم بيتشال عشان النص ما يغطّيش الكرة.
 */
export const TRANSCRIPT_LINES = 4;

export function transcriptView(lines = [], limit = TRANSCRIPT_LINES) {
  if (!Array.isArray(lines) || !lines.length) return [];
  return lines
    .filter((line) => line && typeof line.text === "string" && line.text.trim())
    .slice(-Math.max(1, limit));
}

/** سطر جديد على آخر المكالمة، بحد أقصى من السطور.
 *
 *  القاعدة دي في مكان واحد لأن الكومبوزر بيكتب والملف بيتست من غيره.
 */
// Same append rule as the live transcript (inactivity.appendLiveLine), with
// this screen's shorter limit — one implementation, not two copies.
export const appendTranscript = (lines = [], line, limit = TRANSCRIPT_LINES) =>
  appendLiveLine(lines, line, limit);

// One elapsed formatter for the screen and the floating pill (inactivity.js);
// re-exported so existing imports keep working.
export { formatElapsed } from "./inactivity";
import { appendLiveLine, formatElapsed } from "./inactivity";

export default function VoiceScreen({
  open,
  state = "opening",
  message = "",
  interrupted = false,
  note = "",
  onGesture = null,
  onClose = () => {},
  // Without it the ✕ button only collapses, like before.
  onEndCall = null,
  onInterrupt = () => {},
  muted = false,
  onToggleMute = null,
  labels = {},
  meter = null,
  transcript = [],
  // The timer is single-source-of-truth in the provider: when the caller
  // passes `elapsed`, this screen shows it instead of restarting its own
  // clock at 00:00 mid-call. Without it (standalone use) the local clock
  // below still runs, so the screen keeps working on its own.
  elapsed = null,
  // The inactivity safeguard asks here too, not only in the floating pill:
  // the expanded screen sits above the pill and traps focus, so a prompt
  // shown only in the pill is invisible and unreachable in this view — and
  // the call ends 30s later. The prompt states the deadline outright.
  inactivePrompt = false,
  onStillHere = () => {},
  // Visual assistant: focus changes go up to the provider (and on to the
  // call handle); a server focus request comes back down the same path.
  onVisualFocus = null,
  visualFocusRequest = null,
}) {
  const layerRef = React.useRef(null);
  const dialogRef = React.useRef(null);
  const t = useOptionalT();
  const localElapsed = useElapsed(open && state === "live" && elapsed == null);
  const elapsedShown = elapsed ?? localElapsed;
  // النصوص من القاموس (عربي/إنجليزي)، والاحتياطي هو العربي اللي كان مثبت هنا قبل كده.
  const text = {
    live: t("voice.state.live", "أنت تتحدث الآن"),
    failed: t("voice.state.failed", "تعذّر بدء المكالمة"),
    opening: t("voice.state.opening", "جارٍ تهيئة الميكروفون…"),
    dropped: t("voice.state.dropped", "انقطعت المكالمة قبل أن تنتهي. اضغط الاتصال مرة أخرى لتكمل."),
    ...labels,
  };
  const view = screenView({ state, message, labels: text });
  const [deckOpen, setDeckOpen] = React.useState(false);
  // Ambient tint + orb pulse cue from the decks (deck colour / focus change).
  const [sceneCue, setSceneCue] = React.useState({ accent: null, focusNonce: 0 });
  // Cards float over the scene; the transcript gives them room instead of
  // sliding underneath the glass.
  // Tall portrait cards own the middle now: one transcript line while a
  // deck is open, so the words never slide under the glass.
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const lines = historyOpen
    ? transcriptView(transcript, Number.MAX_SAFE_INTEGER)
    : transcriptView(transcript, deckOpen ? 1 : TRANSCRIPT_LINES);
  // الشاشة كانت rtl مثبتة حتى مع واجهة إنجليزية.
  const direction = useOptionalLang() === "ar" ? "rtl" : "ltr";

  // طبقة النص نفسها بتتحرك بعمق مع الماوس (parallax)، فاللي بيتحرك هو الشاشة كلها.
  React.useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return undefined;
    if (prefersReducedMotion()) return undefined;
    let raf = 0;
    const onMove = (event) => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        const x = (event.clientX / Math.max(1, window.innerWidth)) * 2 - 1;
        const y = (event.clientY / Math.max(1, window.innerHeight)) * 2 - 1;
        layer.style.transform = `perspective(900px) rotateY(${x * 3}deg) rotateX(${-y * 2}deg) translate3d(${x * -10}px, ${y * -6}px, 0)`;
      });
    };
    window.addEventListener("pointermove", onMove);
    return () => {
      window.removeEventListener("pointermove", onMove);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);

  // الفوكس محبوس جوّه الشاشة: المكالمة بتحجب الصفحة كلها، فتاب على عنصر تحتها
  // كان بيوصل لزرار مش شايفه المتصل. البورتال بيخلي الشاشة برة شجرة الصفحة،
  // فالحبس لازم يتحسب من عناصر الشاشة نفسها.
  React.useEffect(() => {
    if (!open) return undefined;
    const previous = typeof document !== "undefined" ? document.activeElement : null;
    const root = dialogRef.current;
    const focusables = () =>
      Array.from(
        root?.querySelectorAll("button:not([disabled]), input:not([disabled]), a[href], select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])") ?? [],
      );
    focusables()[0]?.focus?.();
    const onKey = (event) => {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusables();
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      } else if (!root?.contains(document.activeElement)) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (previous && typeof previous.focus === "function") previous.focus();
    };
  }, [open, onClose]);

  // الصفحة نفسها بتتقفل وقت المكالمة: من غير كده السكرول تحت الشاشة بيفضل شغال،
  // والموبايل بيسحب الصفحة لما المتصل يحاول يمسك الشاشة.
  React.useEffect(() => {
    if (!open) return undefined;
    const root = document.documentElement;
    const previous = root.style.overflow;
    root.style.overflow = "hidden";
    return () => {
      root.style.overflow = previous;
    };
  }, [open]);

  if (!open) return null;

  // بورتال على body: الشاشة كانت `fixed inset-0` جوّه الكومبوزر، وأي أب فيه
  // transform أو backdrop-filter بيحوّل الـfixed لمربّع الأب نفسه — فالمكالمة كانت
  // تطلع شريط صغير في آخر المحادثة بدل ما تغطي الشاشة. البورتال بيفصلها عن أي أب.
  const tree = (
    <div
      data-testid="voice-screen"
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label={t("voice.dialog", "مكالمة صوتية")}
      onClick={onGesture ? (e) => {
        // Deck/control clicks are not screen gestures.
        if (e.target.closest("button, input, a, select, textarea")) return;
        onGesture(e);
      } : undefined}
      dir={direction}
      style={{ backgroundImage: SCREEN_BACKGROUND }}
      className="fixed inset-0 z-[80] flex h-[100dvh] w-screen flex-col items-center justify-center overflow-hidden text-white"
    >
      {/* Only voice-card-in is live (deck + chart cards); the old ring/blob/
          breathe keyframes had no element left using them. */}
      <style>{`@keyframes voice-card-in{from{opacity:0;translate:0 18px;scale:.96}to{opacity:1;translate:0 0;scale:1}}.voice-card-in{animation:voice-card-in .5s cubic-bezier(.22,1,.36,1) backwards}@media (prefers-reduced-motion:reduce){.voice-card-in{animation:none!important}}`}</style>

      {/* المشهد كله 3D: الكرة والسماء والنجوم والأرضية والشبكة في كانفس واحد
          بيغطي الصفحة. النصوص والأزرار فوقه بـDOM عشان تتقرأ وتتست.
          المشهد ده هو اللي جا من كود الواجهة المرفوع (`voice/agent`)، والبديل
          بتاعنا بيفضل شغال لو مفيش WebGL. */}
      <VoiceStage
        state={state}
        meter={meter}
        compact={deckOpen}
        accent={sceneCue.accent}
        focusNonce={sceneCue.focusNonce}
        className="absolute inset-0"
        onTap={onGesture ?? undefined}
      />

      {/* تعتيم خفيف فوق وتحت: بيدي عمق للصفحة وبيخلي النص مقروء على أي لون. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-gradient-to-b from-black/15 via-transparent to-black/35"
      />

      {/* Visual assistant rail + floating cards: only while the call is
          live — never over a failed/opening screen. */}
      <React.Suspense fallback={null}>
      <VisualDecks
        visible={state === "live"}
        onVisualFocus={onVisualFocus}
        visualFocusRequest={visualFocusRequest}
        onOpenChange={setDeckOpen}
        onSceneCue={setSceneCue}
      />
      </React.Suspense>

      <div
        ref={layerRef}
        style={deckOpen ? { paddingTop: "min(74dvh, calc(100dvh - 230px))" } : undefined}
        className={`voice-layer relative flex h-full w-full flex-col items-center justify-end px-6 ${
          deckOpen ? "gap-4 pb-6" : "gap-7 pb-8 pt-16"
        }`}
      >
        {transcript?.some((line) => line?.blocks?.length) ? (
          <React.Suspense fallback={null}>
            <VoiceChart transcript={transcript} deckOpen={deckOpen} />
          </React.Suspense>
        ) : null}
        {lines.length ? (
          <ul
            data-testid="voice-screen-transcript"
            aria-live="polite"
            aria-relevant="additions text"
            className={`mt-auto w-full max-w-xl space-y-2 text-center ${historyOpen ? "max-h-[40dvh] overflow-y-auto" : deckOpen ? "max-h-24 overflow-hidden" : ""}`}
          >
            {lines.map((line, index) => (
              <li
                dir="auto"
                key={`${index}-${line.role}`}
                data-testid={`voice-screen-line-${line.role}`}
                className={
                  line.role === "user"
                    ? "rounded-2xl bg-white/10 px-4 py-2 text-sm text-white/75 backdrop-blur"
                    : "px-4 py-2 text-[15px] font-medium leading-relaxed text-white"
                }
              >
                {line.text}
              </li>
            ))}
          </ul>
        ) : null}
        {(transcript?.length ?? 0) > TRANSCRIPT_LINES ? (
          <button type="button" data-testid="voice-transcript-history"
            aria-expanded={historyOpen} onClick={() => setHistoryOpen((v) => !v)}
            className="relative z-20 rounded-full bg-white/10 px-3 py-1.5 text-[12px] text-white/85 backdrop-blur hover:bg-white/20">
            {historyOpen ? t("voice.transcript.hideHistory", "إخفاء السجل") : t("voice.transcript.history", "سجل الكلام")}
          </button>
        ) : null}
        {state !== "live" ? (
          <a href="/sales-assistant" data-testid="voice-text-fallback" onClick={onClose}
            className="relative z-20 rounded-full bg-white/10 px-3 py-1.5 text-[12px] text-white/85 backdrop-blur hover:bg-white/20">
            {t("voice.textFallback", "اكتب بدل الكلام")}
          </a>
        ) : null}
        {/* Status/timer paint above the deck card if a short viewport squeezes them together; only this box, never the full layer (deck search/arrows stay clickable). */}
        <div className="relative z-20 mt-auto text-center">
          {inactivePrompt ? (
            <div
              data-testid="voice-screen-inactive"
              role="alert"
              className="mb-3 flex items-center justify-center gap-2 rounded-2xl border border-white/20 bg-white/10 px-4 py-2.5 text-sm backdrop-blur"
            >
              <span>{t("voice.floating.stillThere", "هل ما زلت هنا؟ ستنتهي المكالمة خلال 30 ثانية إذا لم تردّ.")}</span>
              <button
                type="button"
                data-testid="voice-screen-still-here"
                onClick={onStillHere}
                className="shrink-0 rounded-lg bg-white px-3 py-1 text-[13px] font-medium text-black"
              >
                {t("voice.floating.imHere", "أنا هنا")}
              </button>
            </div>
          ) : null}
          <p
            data-testid="voice-screen-state"
            role="status"
            aria-live="polite"
            aria-atomic="true"
            className="text-lg font-semibold drop-shadow-[0_2px_18px_rgba(0,0,0,.8)]"
          >
            {muted && state === "live"
              ? t("voice.floating.muted", "الميكروفون مكتوم")
              : view.text}
          </p>
          {state === "live" ? (
            <p
              data-testid="voice-screen-timer"
              className="mt-1 font-mono text-sm text-white/60"
            >
              {formatElapsed(elapsedShown)}
            </p>
          ) : null}
          {note ? (
            <p
              data-testid="voice-screen-note"
              className="mt-2 font-mono text-[11px] text-white/40"
            >
              {note}
            </p>
          ) : null}
        </div>

        <div className="relative mb-2 flex items-center gap-4">
          {/* Minimise: back to the floating circle, call still live. Before
              this the only way back was Escape — there was no visible control. */}
          <button
            type="button"
            data-testid="voice-screen-minimize"
            onClick={onClose}
            aria-label={t("voice.floating.minimize", "تصغير المكالمة")}
            title={t("voice.floating.minimize", "تصغير المكالمة")}
            className="grid h-14 w-14 place-items-center rounded-full border border-white/15 bg-white/10 text-white/90 backdrop-blur transition hover:bg-white/20"
          >
            <ChevronDown className="h-6 w-6" aria-hidden />
          </button>
          {onToggleMute ? (
            <button
              type="button"
              data-testid="voice-screen-mute"
              onClick={onToggleMute}
              aria-pressed={muted}
              aria-label={muted ? t("voice.floating.unmute", "تشغيل الميكروفون") : t("voice.floating.mute", "كتم الميكروفون")}
              title={muted ? t("voice.floating.unmute", "تشغيل الميكروفون") : t("voice.floating.mute", "كتم الميكروفون")}
              className={`grid h-14 w-14 place-items-center rounded-full border backdrop-blur transition ${
                muted
                  ? "border-red-300/40 bg-red-500/25 text-red-100 hover:bg-red-500/35"
                  : "border-white/15 bg-white/10 text-white/90 hover:bg-white/20"
              }`}
            >
              {muted ? <MicOff className="h-6 w-6" aria-hidden /> : <Mic className="h-6 w-6" aria-hidden />}
            </button>
          ) : null}
          <button
            type="button"
            data-testid="voice-screen-interrupt"
            onClick={onInterrupt}
            disabled={!view.canInterrupt}
            className="rounded-full border border-white/15 bg-white/10 px-5 py-3 text-sm font-medium text-white/90 backdrop-blur transition hover:bg-white/20 disabled:opacity-40"
          >
            {interrupted ? t("voice.interrupted", "تم إسكات المساعد") : t("voice.interrupt", "مقاطعة")}
          </button>
          <button
            type="button"
            data-testid="voice-screen-close"
            onClick={onEndCall ?? onClose}
            aria-label={t("voice.end", "إنهاء المكالمة")}
            className="grid h-14 w-14 place-items-center rounded-full bg-red-500 text-white shadow-lg shadow-red-500/30 transition hover:bg-red-600"
          >
            <span className="text-xl" aria-hidden>
              ✕
            </span>
          </button>
        </div>
      </div>
    </div>
  );

  if (typeof document === "undefined") return tree;
  return createPortal(tree, document.body);
}
