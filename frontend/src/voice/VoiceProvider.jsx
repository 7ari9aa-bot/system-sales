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
 *    - expanded / floating presentation: the floating pill is the default; the
 *      full-screen VoiceScreen is the EXPANDED view, not a takeover
 *
 *  Honest limits, stated where they bite: on mobile web, background audio is
 *  best-effort — iOS Safari suspends AudioContext and background tabs, so a call
 *  can go quiet when the tab is backgrounded even though the session stays open.
 *  True lock-screen background on mobile web would need PWA/service-worker work
 *  later; nothing here promises it. A page reload ends the call (the session is
 *  re-openable from the same thread; the transcript is already saved server-side).
 *
 *  The transcript is NEVER cleared on call end: the lines stay visible in the
 *  thread, and the chat page's onCallEnd re-fetch is the durability backstop.
 */

import React from "react";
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
  const [callThreadId, setCallThreadId] = React.useState(null);

  const threadIdRef = React.useRef(undefined);
  const hooksRef = React.useRef({ onCallEnd: null, onThread: null });
  const lastActivityRef = React.useRef(Date.now());
  const promptedAtRef = React.useRef(null);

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
          if (state === STREAM_STATE.LIVE) setLiveSince((cur) => cur ?? Date.now());
        }
      },
      onEnd: () => {
        hooksRef.current.onCallEnd?.();
        // The transcript stays: the call's lines are part of the thread now, and
        // the chat re-fetch after the call is what makes them durable.
        setExpanded(false);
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

  // The provider outlives every page: unmounting it (app shutdown) is the only
  // time a call is stopped from here. Leaving a page never stops a call.
  React.useEffect(() => () => controllerRef.current?.stop(), []);

  const toggleCall = React.useCallback(
    (threadId) => {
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
        // Closing the pill ends the call; collapsing the expanded screen does not.
        if (expanded) {
          setExpanded(false);
          return;
        }
        controllerRef.current?.toggle();
        return;
      }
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
      controllerRef.current?.toggle();
    },
    [micPrompt, expanded],
  );

  const endCall = React.useCallback(() => {
    controllerRef.current?.stop();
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
      callThreadId,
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
      {calling ? <FloatingVoiceCall /> : null}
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
        onGesture={micPrompt ? resumeMic : null}
        onClose={() => setExpanded(false)}
        onInterrupt={interrupt}
      />
    </VoiceContext.Provider>
  );
}
