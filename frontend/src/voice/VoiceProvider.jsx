/** App-level voice state: the call lives here, not in any page.
 *
 *  The old design kept the whole call inside the sales-assistant Composer, so
 *  leaving the page (or unmounting the composer) ended the call. Here the session,
 *  mic, player and socket live in this provider, mounted at the app root, so the
 *  call survives route changes and the owner can keep working in the dashboard
 *  while talking — the phone-call model (Gemini's floating circle, ChatGPT's
 *  background conversations).
 *
 *  What this provider owns:
 *    - the call controller (createCallController over browserCall), one call at a time
 *    - the live transcript: final lines accumulate (shown in the chat thread while
 *      the call runs); partial captions stay interim and never become messages
 *    - the inactivity safeguard: no audio either direction for 60s prompts
 *      "are you still there?", and the call ends itself 30s after the prompt
 *      if nobody answers by speaking
 *    - expanded / floating presentation: the floating circle is the default;
 *      the full-screen VoiceScreen is the EXPANDED view, not a takeover. The
 *      circle is visible even when idle, so voice can start from any
 *      dashboard page — tapping it starts the call, tapping it live opens
 *      the compact panel. The idle circle is dismissible (HAMED 2026-12-07):
 *      its × hides it for this browser session; starting a call from
 *      anywhere, or signing in again, brings it back.
 *
 *  Honest limits, stated where they bite: on mobile web, background audio is
 *  best-effort — iOS Safari suspends AudioContext and background tabs, so a call
 *  can go quiet when the tab is backgrounded even though the session stays open.
 *  True lock-screen background on mobile web would need PWA/service-worker work
 *  later; nothing here promises it. A page reload ends the call (the WebRTC
 *  session cannot survive it), so a live call is recorded in sessionStorage
 *  and the circle offers a visible reconnect after a reload instead of
 *  silently dropping the call; the transcript is already saved server-side.
 *
 *  The transcript is NEVER cleared on call end: the lines stay visible in the
 *  thread, and the chat page's onCallEnd re-fetch is the durability backstop.
 *
 *  The call timer is single-source-of-truth here (`elapsedSeconds`, ticking
 *  from `liveSince`): the floating circle and the full-screen screen both
 *  read it, so they can never disagree the way two local timers did.
 */

import React from "react";
import { useLocation } from "react-router-dom";
import { useOptionalAuth } from "@/lib/AuthContext";
import { MIC_ERROR_TEXT, STREAM_STATE, closeVoiceSession, openVoiceSession, startBrowserCall } from "./browserCall";
import { audioDebugNote, socketDebugNote } from "./debugNotes";
import { createLevelMeter } from "./orb/levels";
import { INTERRUPT_EVENTS, afterInterrupt, interruptEventForLine } from "./interruptFeedback";
import { createCallController } from "@/components/salesAssistant/callControl";
import { callButtonAction, PRESS } from "@/components/salesAssistant/callButtonPress";
import { appendLiveLine, inactivityDecision } from "./inactivity";
import VoiceScreen from "./VoiceScreen";
import FloatingVoiceCall from "./FloatingVoiceCall";
import { useT } from "@/lib/i18n";

const VoiceContext = React.createContext(null);

export function useVoice() {
  const ctx = React.useContext(VoiceContext);
  if (!ctx) throw new Error("useVoice must be used inside <VoiceProvider>");
  return ctx;
}

/** Same hook, but null outside the provider — for pages that may render before
 *  the provider mounts (tests, marketing shell). */
export function useOptionalVoice() {
  return React.useContext(VoiceContext);
}

const LEVEL_ACTIVITY = 0.02;

/** Dashboard pages, mirroring PathRouter: the idle circle lives on these and
 *  nowhere else — never on login/register or the public site. */
export const DASHBOARD_VOICE_PATHS = [
  "/dashboard",
  "/inbox",
  "/instagram",
  "/facebook",
  "/customers",
  "/products",
  "/inventory",
  "/pos",
  "/cashier",
  "/sales-assistant",
  "/marketing",
  "/brand-marketing",
  "/analytics",
  "/owner",
  "/usage",
  "/website",
  "/settings",
  "/orders",
  "/value",
];

export function shouldShowIdleVoiceCircle(pathname = "", user = null) {
  if (!user) return false;
  return DASHBOARD_VOICE_PATHS.some((base) => pathname === base || pathname.startsWith(`${base}/`));
}

/** Whole seconds since the call went live — the one timer every surface reads. */
export function elapsedSince(liveSince, nowMs = Date.now()) {
  if (!liveSince) return 0;
  return Math.max(0, Math.floor((nowMs - liveSince) / 1000));
}

/** The failure a finished call leaves behind, as the circle shows it.
 *
 *  Live 2026-12-06: a call that failed to connect vanished silently — the
 *  state machine recorded the failure (callError) but the panel had already
 *  closed and no surface rendered it. A mic failure and a connection failure
 *  are different failures with different next steps, and the platform tells
 *  them apart (onMicError codes vs the connection states), so the record
 *  keeps the kind: ``mic_denied`` is a permission the owner can grant from
 *  the lock icon, ``mic`` is a missing/broken mic, ``connection`` is
 *  everything else. Null while a call runs or when there is no failure.
 *  Pure, so the circle test can drive it without mounting the provider. */
export function callFailureFor({ calling, micError, callError }, t) {
  if (calling) return null;
  if (micError) {
    const key = micError.replace(/^mic_/, "");
    return {
      kind: micError === "mic_denied" ? "mic_denied" : "mic",
      message: t(`voice.mic.${key}`, MIC_ERROR_TEXT[micError] ?? MIC_ERROR_TEXT.mic_failed),
    };
  }
  if (callError) return { kind: "connection", message: callError };
  return null;
}

/** A live call, recorded while it runs so a full page load — which kills the
 *  WebRTC session — can offer a reconnect instead of silently dropping it.
 *  sessionStorage, not localStorage: a reload in this tab recovers; a new tab
 *  tomorrow does not pretend a call is still there. Stale after 30 minutes. */
export const INTERRUPTED_CALL_KEY = "fihrist:voice-interrupted-call";
const INTERRUPTED_CALL_MAX_AGE_MS = 30 * 60_000;

export function readInterruptedCall(storage = globalThis.sessionStorage) {
  try {
    const raw = storage?.getItem?.(INTERRUPTED_CALL_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || !Number.isFinite(parsed?.at)) return null;
    if (Date.now() - parsed.at > INTERRUPTED_CALL_MAX_AGE_MS) return null;
    return { threadId: parsed.threadId ?? null, at: parsed.at };
  } catch {
    return null;
  }
}

export function writeInterruptedCall(storage, entry) {
  try {
    storage?.setItem?.(INTERRUPTED_CALL_KEY, JSON.stringify(entry));
  } catch {
    /* the call still runs; only the reload recovery is lost */
  }
}

export function clearInterruptedCall(storage = globalThis.sessionStorage) {
  try {
    storage?.removeItem?.(INTERRUPTED_CALL_KEY);
  } catch {
    /* a stale marker is ignored by age anyway */
  }
}

/** The owner's dismissal of the idle circle (HAMED 2026-12-07): hide it for
 *  this browser session. sessionStorage, not localStorage: a reload in this
 *  tab keeps it hidden, a new sign-in (fresh tab/session) shows it again.
 *  Starting a call clears it too, so the "تحدّث معي" entry re-shows the
 *  circle. Same shape as the interrupted-call marker above. */
export const CIRCLE_DISMISSED_KEY = "fihrist:voice-circle-dismissed";

export function readCircleDismissed(storage = globalThis.sessionStorage) {
  try {
    return storage?.getItem?.(CIRCLE_DISMISSED_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeCircleDismissed(storage = globalThis.sessionStorage) {
  try {
    storage?.setItem?.(CIRCLE_DISMISSED_KEY, "1");
  } catch {
    /* the circle still hides for this render; only the persistence is lost */
  }
}

export function clearCircleDismissed(storage = globalThis.sessionStorage) {
  try {
    storage?.removeItem?.(CIRCLE_DISMISSED_KEY);
  } catch {
    /* a stale flag is ignored once the call starts anyway */
  }
}

/** The pathname when a Router is around, null when there is none (tests that
 *  render the provider standalone). `useLocation` throws outside a Router,
 *  but its `useContext` already ran before the invariant throws, so catching
 *  it here keeps the hook order stable. */
function useOptionalLocation() {
  try {
    return useLocation();
  } catch {
    return null;
  }
}

export default function VoiceProvider({ children }) {
  const t = useT();
  const clientKeyRef = React.useRef(
    typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `call-${Date.now()}`,
  );
  const controllerRef = React.useRef(null);
  const meterRef = React.useRef(null);
  if (!meterRef.current) meterRef.current = createLevelMeter();

  const [calling, setCalling] = React.useState(false);
  const [callState, setCallState] = React.useState(STREAM_STATE.IDLE);
  const [callError, setCallError] = React.useState(null);
  const [socketNote, setSocketNote] = React.useState("");
  const [audioNote, setAudioNote] = React.useState("");
  const [micPrompt, setMicPrompt] = React.useState(false);
  const [micError, setMicError] = React.useState("");
  const [transcript, setTranscript] = React.useState([]);
  const [interim, setInterim] = React.useState(null);
  const [interrupted, setInterrupted] = React.useState(false);
  const [expanded, setExpanded] = React.useState(false);
  const [muted, setMuted] = React.useState(false);
  const [inactivePrompt, setInactivePrompt] = React.useState(false);
  const [liveSince, setLiveSince] = React.useState(null);
  const [elapsedSeconds, setElapsedSeconds] = React.useState(0);
  const [interruptedCall, setInterruptedCall] = React.useState(() => readInterruptedCall());
  const [callThreadId, setCallThreadId] = React.useState(null);
  // The idle circle is dismissible (HAMED 2026-12-07): hidden for this
  // browser session once the owner taps its ×.
  const [circleDismissed, setCircleDismissed] = React.useState(() => readCircleDismissed());
  // Visual assistant: the server can ask the screen to show an item
  // ({deck, itemId, nonce} — nonce so the same item can be asked twice).
  const [visualFocusRequest, setVisualFocusRequest] = React.useState(null);
  const visualNonceRef = React.useRef(0);

  const threadIdRef = React.useRef(undefined);
  const hooksRef = React.useRef({ onCallEnd: null, onThread: null });
  const lastActivityRef = React.useRef(Date.now());
  const promptedAtRef = React.useRef(null);
  // True only when the owner ended the call on purpose: a dropped or timed-out
  // call leaves the reload marker standing, so the circle can offer a reconnect.
  const explicitEndRef = React.useRef(false);

  // The idle circle shows only on dashboard pages, for a signed-in user.
  const location = useOptionalLocation();
  const auth = useOptionalAuth();
  const showIdleCircle = shouldShowIdleVoiceCircle(location?.pathname ?? "", auth?.user ?? null);

  const markActivity = React.useCallback(() => {
    lastActivityRef.current = Date.now();
    promptedAtRef.current = null;
    setInactivePrompt(false);
  }, []);

  const setChatHooks = React.useCallback((hooks) => {
    hooksRef.current = { ...hooksRef.current, ...hooks };
  }, []);

  if (!controllerRef.current) {
    controllerRef.current = createCallController({
      openSession: () =>
        openVoiceSession({ clientKey: clientKeyRef.current, threadId: threadIdRef.current }),
      startCall: (options) =>
        startBrowserCall({
          ...options,
          onSocket: (event) => setSocketNote(socketDebugNote(event.type, event.code)),
          onAudio: ({ frames }) => {
            setMicPrompt(false);
            setAudioNote(audioDebugNote(frames));
            markActivity();
          },
          onLevel: (levels) => {
            const meter = meterRef.current;
            if (levels?.assistant != null) {
              meter.setAssistant(levels.assistant);
              if (levels.assistant > LEVEL_ACTIVITY) markActivity();
            }
            if (levels?.mic != null) {
              meter.setMic(levels.mic);
              if (levels.mic > LEVEL_ACTIVITY) markActivity();
            }
          },
          onTranscript: (line) => {
            markActivity();
            if (line.status === "partial") {
              setInterim({ role: line.role, text: line.text });
              return;
            }
            setInterim(null);
            setTranscript((current) => appendLiveLine(current, line));
            setInterrupted((current) => afterInterrupt(current, interruptEventForLine(line)));
          },
          onVisualFocusRequest: ({ deck, itemId }) => {
            visualNonceRef.current += 1;
            setVisualFocusRequest({ deck, itemId: itemId ?? null, nonce: visualNonceRef.current });
            // Showing is the point: expand so the owner actually sees it.
            setExpanded(true);
          },
          onNeedsGesture: () => setMicPrompt(true),
          onMicError: ({ code }) => {
            setMicPrompt(false);
            setMicError(code);
          },
        }),
      resetSession: async () => {
        clientKeyRef.current =
          typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `call-${Date.now()}`;
      },
      onSession: ({ threadId: adopted }) => {
        if (adopted) {
          setCallThreadId(adopted);
          hooksRef.current.onThread?.(adopted);
        }
      },
      endSession: ({ sessionId, reason }) => closeVoiceSession(sessionId, reason),
      onChange: ({ calling: next, error, state }) => {
        setCalling(next);
        setCallError(error);
        if (state) {
          setCallState(state);
          if (state === STREAM_STATE.LIVE) {
            setLiveSince((cur) => cur ?? Date.now());
            // A live call is recorded the moment it goes live, so a full page
            // load mid-call can offer a reconnect instead of losing it silently.
            writeInterruptedCall(globalThis.sessionStorage, {
              threadId: threadIdRef.current ?? null,
              at: Date.now(),
            });
          }
        }
      },
      onEnd: () => {
        hooksRef.current.onCallEnd?.();
        // An unexpected end (drop, timeout) leaves the marker standing and
        // surfaces the reconnect offer right away; an explicit end clears it.
        if (!explicitEndRef.current) {
          const marker = readInterruptedCall();
          if (marker) setInterruptedCall(marker);
        }
        explicitEndRef.current = false;
        // The transcript stays: the call's lines are part of the thread now, and
        // the chat re-fetch after the call is what makes them durable.
        setExpanded(false);
        setVisualFocusRequest(null);
        setMicPrompt(false);
        setMicError("");
        setAudioNote("");
        setInterim(null);
        setLiveSince(null);
        setMuted(false);
        promptedAtRef.current = null;
        setInactivePrompt(false);
        setInterrupted((current) => afterInterrupt(current, INTERRUPT_EVENTS.CALL_END));
      },
    });
  }

  // The inactivity safeguard, ticking once a second while a call is live.
  React.useEffect(() => {
    if (!calling || callState !== STREAM_STATE.LIVE) return undefined;
    const id = setInterval(() => {
      const decision = inactivityDecision({
        nowMs: Date.now(),
        lastActivityMs: lastActivityRef.current,
        promptedAtMs: promptedAtRef.current,
      });
      if (decision === "prompt") {
        promptedAtRef.current = Date.now();
        setInactivePrompt(true);
      } else if (decision === "end") {
        controllerRef.current?.stop();
      }
    }, 1000);
    return () => clearInterval(id);
  }, [calling, callState]);

  // The one call timer: the circle and the full-screen screen both read
  // `elapsedSeconds`, so they can never disagree.
  React.useEffect(() => {
    if (!calling || !liveSince) {
      setElapsedSeconds(0);
      return undefined;
    }
    const tick = () => setElapsedSeconds(elapsedSince(liveSince));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [calling, liveSince]);

  // The provider outlives every page: unmounting it (app shutdown) is the only
  // time a call is stopped from here. Leaving a page never stops a call.
  React.useEffect(() => () => controllerRef.current?.stop(), []);

  const toggleCall = React.useCallback(
    (threadId, options) => {
      if (threadId !== undefined) threadIdRef.current = threadId;
      const action = callButtonAction({
        calling: Boolean(controllerRef.current?.calling),
        micPrompt,
      });
      if (action === PRESS.RESUME_MIC) {
        controllerRef.current
          ?.resumeMic()
          .then((resumed) => {
            if (resumed) setMicPrompt(false);
          })
          .catch(() => {});
        return;
      }
      if (action === PRESS.CLOSE) {
        // Closing the circle ends the call; collapsing the expanded screen does not.
        if (expanded) {
          setExpanded(false);
          return;
        }
        explicitEndRef.current = true;
        clearInterruptedCall();
        setInterruptedCall(null);
        controllerRef.current?.toggle();
        return;
      }
      explicitEndRef.current = false;
      setCallError(null);
      setCallState(STREAM_STATE.OPENING);
      setMicPrompt(false);
      setTranscript([]);
      setInterim(null);
      setMicError("");
      setAudioNote("");
      setLiveSince(null);
      lastActivityRef.current = Date.now();
      promptedAtRef.current = null;
      setInactivePrompt(false);
      setInterrupted((current) => afterInterrupt(current, INTERRUPT_EVENTS.CALL_START));
      // Starting a call restores a dismissed circle: the "تحدّث معي" entry
      // (or any other start) re-shows it, and it stays visible afterwards.
      clearCircleDismissed();
      setCircleDismissed(false);
      // Live-review round 4: starting from the sales-assistant page
      // opens the full-screen VoiceScreen (HAMED's intentional voice
      // page, with the visual deck) — it used to start floating, so
      // the deck was reachable only via a tiny expand icon inside the
      // floating panel and the owner landed on an opaque card over
      // whatever page they opened next. Starting from the floating
      // circle elsewhere stays floating, to keep working.
      if (options?.expand) setExpanded(true);
      controllerRef.current?.toggle();
    },
    [micPrompt, expanded],
  );

  const endCall = React.useCallback(() => {
    explicitEndRef.current = true;
    clearInterruptedCall();
    setInterruptedCall(null);
    controllerRef.current?.stop();
  }, []);

  /** Reopen the thread a reload (or a drop) killed: same thread, new session. */
  const reconnectCall = React.useCallback(() => {
    const marker = interruptedCall ?? readInterruptedCall();
    clearInterruptedCall();
    setInterruptedCall(null);
    toggleCall(marker?.threadId ?? undefined);
  }, [interruptedCall, toggleCall]);

  const dismissInterruptedCall = React.useCallback(() => {
    clearInterruptedCall();
    setInterruptedCall(null);
  }, []);

  const dismissCallFailure = React.useCallback(() => {
    setCallError(null);
    setMicError("");
  }, []);

  const dismissCircle = React.useCallback(() => {
    writeCircleDismissed();
    setCircleDismissed(true);
  }, []);

  // The discoverable way back (UX pass part 2, finding 8): the edge tab the
  // dismissed circle leaves behind calls this. Starting a call and the next
  // sign-in still restore it too — this only adds the visible path that was
  // missing, it does not change the sessionStorage dismissal itself.
  const restoreCircle = React.useCallback(() => {
    clearCircleDismissed();
    setCircleDismissed(false);
  }, []);

  const sendVisualFocus = React.useCallback((context) => {
    controllerRef.current?.sendVisualContext?.(context ?? null);
  }, []);

  const interrupt = React.useCallback(() => {
    controllerRef.current?.interrupt();
    setInterrupted((current) => afterInterrupt(current, INTERRUPT_EVENTS.INTERRUPT));
  }, []);

  const resumeMic = React.useCallback(async () => {
    const resumed = await controllerRef.current?.resumeMic();
    if (resumed) setMicPrompt(false);
    return resumed;
  }, []);

  const toggleMute = React.useCallback(() => {
    setMuted((current) => {
      const next = !current;
      controllerRef.current?.mute?.(next);
      return next;
    });
  }, []);

  const value = React.useMemo(
    () => ({
      calling,
      callState,
      callError,
      callFailure: callFailureFor({ calling, micError, callError }, t),
      dismissCallFailure,
      transcript,
      interim,
      interrupted,
      expanded,
      setExpanded,
      muted,
      toggleMute,
      inactivePrompt,
      clearInactivePrompt: markActivity,
      liveSince,
      elapsedSeconds,
      interruptedCall,
      reconnectCall,
      dismissInterruptedCall,
      callThreadId,
      circleDismissed,
      dismissCircle,
      restoreCircle,
      micPrompt,
      micError,
      meter: meterRef.current,
      toggleCall,
      endCall,
      interrupt,
      resumeMic,
      setChatHooks,
      // The expanded screen still shows the last 4 lines, like before.
      screenTranscript: transcript,
    }),
    [
      calling,
      callState,
      callError,
      transcript,
      interim,
      interrupted,
      expanded,
      muted,
      inactivePrompt,
      liveSince,
      elapsedSeconds,
      interruptedCall,
      reconnectCall,
      dismissInterruptedCall,
      dismissCallFailure,
      circleDismissed,
      dismissCircle,
      restoreCircle,
      callThreadId,
      micPrompt,
      micError,
      toggleCall,
      endCall,
      interrupt,
      resumeMic,
      setChatHooks,
      markActivity,
      toggleMute,
      t,
    ],
  );

  const note = micPrompt
    ? t("voice.mic.prompt", "اضغط على الشاشة لتشغيل الميكروفون")
    : micError
      ? t(`voice.mic.${micError.replace(/^mic_/, "")}`, MIC_ERROR_TEXT[micError] ?? MIC_ERROR_TEXT.mic_failed)
      : audioNote || socketNote;

  return (
    <VoiceContext.Provider value={value}>
      {children}
      {calling || showIdleCircle ? <FloatingVoiceCall /> : null}
      <VoiceScreen
        open={expanded && calling}
        state={callState}
        message={callError ?? ""}
        meter={meterRef.current}
        transcript={transcript}
        inactivePrompt={inactivePrompt}
        onStillHere={markActivity}
        interrupted={interrupted}
        note={note}
        elapsed={elapsedSeconds}
        onGesture={micPrompt ? resumeMic : null}
        onClose={() => setExpanded(false)}
        onEndCall={endCall}
        onInterrupt={interrupt}
        muted={muted}
        onToggleMute={toggleMute}
        onVisualFocus={sendVisualFocus}
        visualFocusRequest={visualFocusRequest}
      />
    </VoiceContext.Provider>
  );
}
