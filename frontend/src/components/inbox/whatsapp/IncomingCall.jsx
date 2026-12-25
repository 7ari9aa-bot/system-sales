/**
 * Incoming WhatsApp call, WhatsApp Web shape: a dark call surface
 * (the --wa-call-bg dark surface) with a large avatar, the caller, and only Accept/Decline
 * before answering — mute/speaker appear during the call, as in the
 * real app. Audio is WebRTC: the SDP offer arrives from Meta through
 * the pending-calls endpoint, the browser answers, and pre_accept +
 * accept go back through FIHRIST.
 */
import React, { useEffect, useRef, useState } from "react";
import { Phone, PhoneOff, Mic, MicOff } from "lucide-react";
import { api } from "@/lib/api";

export default function IncomingCall() {
  const [call, setCall] = useState(null);
  const [state, setState] = useState("ringing"); // ringing | live
  const [muted, setMuted] = useState(false);
  const pcRef = useRef(null);
  const streamRef = useRef(null);
  const audioRef = useRef(null);

  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const row = await api("/whatsapp/calls/pending");
        const first = (row.calls || [])[0];
        if (alive && first && !pcRef.current) setCall(first);
      } catch {
        /* not connected / no permission: stay silent */
      }
    };
    void poll();
    const timer = setInterval(poll, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  if (!call) return null;

  const cleanup = () => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    pcRef.current?.close();
    pcRef.current = null;
    streamRef.current = null;
    setCall(null);
    setState("ringing");
    setMuted(false);
  };

  const accept = async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    streamRef.current = stream;
    const pc = new RTCPeerConnection();
    pcRef.current = pc;
    stream.getTracks().forEach((track) => pc.addTrack(track, stream));
    pc.ontrack = (event) => {
      if (audioRef.current) audioRef.current.srcObject = event.streams[0];
    };
    await pc.setRemoteDescription({ type: "offer", sdp: call.sdp });
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    await api("/whatsapp/calls/action", {
      method: "POST",
      body: { action: "pre_accept", call_id: call.call_id, sdp: answer.sdp },
    });
    await api("/whatsapp/calls/action", {
      method: "POST",
      body: { action: "accept", call_id: call.call_id, sdp: answer.sdp },
    });
    setState("live");
  };

  const end = async (action) => {
    try {
      await api("/whatsapp/calls/action", {
        method: "POST",
        body: { action, call_id: call.call_id },
      });
    } finally {
      cleanup();
    }
  };

  const toggleMute = () => {
    const next = !muted;
    streamRef.current?.getAudioTracks().forEach((track) => {
      track.enabled = !next;
    });
    setMuted(next);
  };

  return (
    <div
      data-testid="wa-incoming-call"
      className="fixed inset-0 z-[120] flex flex-col items-center justify-center bg-[var(--wa-call-bg)] text-[var(--wa-call-text)]"
      style={{ fontFamily: '"Segoe UI","Helvetica Neue",Helvetica,Arial,sans-serif' }}
    >
      <audio ref={audioRef} autoPlay />
      <div className="grid h-36 w-36 place-items-center rounded-full bg-[var(--wa-call-avatar-bg)] text-5xl text-[var(--wa-call-muted)]">
        {(call.customer_ref || "?").slice(-2)}
      </div>
      <div className="mt-6 text-[26px] leading-8" dir="ltr">{call.customer_ref || ""}</div>
      <div className="mt-1 text-[15px] text-[var(--wa-call-muted)]">
        {state === "ringing" ? "مكالمة صوتية من واتساب…" : "مكالمة جارية"}
      </div>
      <div className="mt-14 flex items-center gap-10">
        {state === "live" && (
          <button type="button" aria-label="كتم" onClick={toggleMute}
            className="grid h-14 w-14 place-items-center rounded-full bg-[var(--wa-call-control-bg)] text-white">
            {muted ? <MicOff size={24} /> : <Mic size={24} />}
          </button>
        )}
        {state === "ringing" && (
          <button type="button" aria-label="رد" onClick={() => void accept()}
            className="grid h-16 w-16 place-items-center rounded-full bg-[var(--wa-green)] text-white">
            <Phone size={28} />
          </button>
        )}
        <button type="button" aria-label={state === "ringing" ? "رفض" : "إنهاء"}
          onClick={() => void end(state === "ringing" ? "reject" : "terminate")}
          className="grid h-16 w-16 place-items-center rounded-full bg-[var(--wa-call-decline)] text-white">
          <PhoneOff size={28} />
        </button>
      </div>
    </div>
  );
}
