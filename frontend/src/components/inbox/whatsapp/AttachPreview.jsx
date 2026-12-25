import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertIcon, CloseIcon, FileIcon, MicIcon, PlayIcon, SendIcon } from "./icons";
import { CAPTION_MAX, canCaption, fileSizeLabel, formatDuration } from "./attachments";

const WORDS = {
  ar: { title: "معاينة", caption: "أضف تعليقًا", send: "إرسال", cancel: "إلغاء", uploading: "جارٍ الرفع", retry: "إعادة المحاولة", noCaption: "لا يمكن إضافة تعليق على هذا النوع", sticker: "ملصق", audio: "رسالة صوتية", over: "تجاوزت الحد" },
  en: { title: "Preview", caption: "Add a caption", send: "Send", cancel: "Cancel", uploading: "Uploading", retry: "Try again", noCaption: "This type cannot have a caption", sticker: "Sticker", audio: "Voice message", over: "Over the limit" },
};


const FALLBACK_BARS = [8, 14, 20, 12, 24, 16, 28, 18, 12, 22, 26, 14, 20, 10, 18, 24, 16, 12, 20, 26, 14, 18, 10, 22, 16, 24, 12, 18, 8, 14];
const SPEEDS = [1, 1.5, 2];

/**
 * A voice note about to be sent, in WhatsApp's own shape: a compact bubble
 * card above the composer — avatar with a mic badge, play/pause, the real
 * waveform (decoded from the recording), duration, playback speed, delete
 * and send. It used to take the whole conversation with a green filename
 * header and the browser's native player on a blank page (HAMED screenshot).
 * WhatsApp's Cloud API takes no caption on audio, so there is no caption
 * field here at all — the note under the card says so plainly.
 */
function VoicePreview({ file, url, busy, error, lang, onSend, onCancel }) {
  const ar = lang === "ar";
  const audioRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  const [position, setPosition] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [bars, setBars] = useState(FALLBACK_BARS);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
        if (!Ctx || !file?.arrayBuffer) return;
        const ctx = new Ctx();
        const decoded = await ctx.decodeAudioData(await file.arrayBuffer());
        void ctx.close?.();
        if (!alive) return;
        const data = decoded.getChannelData(0);
        const count = 30;
        const step = Math.max(1, Math.floor(data.length / count));
        const peaks = Array.from({ length: count }, (_, i) => {
          let peak = 0;
          for (let j = i * step; j < Math.min(data.length, (i + 1) * step); j += Math.max(1, Math.floor(step / 64))) {
            peak = Math.max(peak, Math.abs(data[j]));
          }
          return Math.max(5, Math.round(peak * 30));
        });
        setBars(peaks);
        if (decoded.duration) setDuration(decoded.duration);
      } catch { /* fallback bars stay; playback still works */ }
    })();
    return () => { alive = false; };
  }, [file]);

  const toggle = () => {
    const audio = audioRef.current;
    if (!audio || failed) return;
    if (audio.paused) audio.play().then(() => setPlaying(true)).catch(() => setFailed(true));
    else { audio.pause(); setPlaying(false); }
  };
  const cycleSpeed = () => {
    const next = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length];
    setSpeed(next);
    if (audioRef.current) audioRef.current.playbackRate = next;
  };
  const seek = (e) => {
    const audio = audioRef.current;
    if (!audio || !duration) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    audio.currentTime = ratio * duration;
    setPosition(audio.currentTime);
  };
  const ratio = duration ? Math.min(1, position / duration) : 0;

  return (
    <div role="dialog" aria-modal="false" aria-label={ar ? "رسالة صوتية" : "Voice message"} data-testid="voice-preview"
      dir={ar ? "rtl" : "ltr"}
      className="inbox-panel-in absolute inset-x-3 bottom-3 z-40 rounded-2xl bg-[var(--wa-bg-panel)] p-3 shadow-[0_8px_28px_rgba(11,20,26,0.28)] ring-1 ring-[color:var(--wa-divider)] sm:inset-x-auto sm:end-4 sm:w-[460px]"
      onKeyDown={(e) => { if (e.key === "Escape" && !busy) onCancel?.(); }}>
      {url && (
        <audio ref={audioRef} src={url} preload="metadata" data-testid="preview-audio" className="hidden"
          onLoadedMetadata={(e) => { if (e.currentTarget.duration && Number.isFinite(e.currentTarget.duration)) setDuration(e.currentTarget.duration); }}
          onTimeUpdate={(e) => setPosition(e.currentTarget.currentTime || 0)}
          onEnded={() => { setPlaying(false); setPosition(0); }}
          onError={() => { setFailed(true); setPlaying(false); }} />
      )}
      <div className="flex items-center gap-3">
        <span className="relative grid h-12 w-12 shrink-0 place-items-center rounded-full bg-[var(--wa-bg-hover)] text-[color:var(--wa-text-icon)]" aria-hidden="true">
          <MicIcon size={24} />
          <span className="absolute -bottom-0.5 -end-0.5 grid h-5 w-5 place-items-center rounded-full bg-[var(--wa-green)] text-white ring-2 ring-[var(--wa-bg-panel)]"><MicIcon size={11} /></span>
        </span>
        <button type="button" onClick={toggle} disabled={!url || failed} data-testid="voice-preview-toggle"
          aria-label={playing ? (ar ? "إيقاف مؤقت" : "Pause") : (ar ? "تشغيل" : "Play")}
          className="inbox-press grid h-11 w-11 shrink-0 place-items-center rounded-full text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)] disabled:opacity-50">
          {playing
            ? <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1" /><rect x="14" y="5" width="4" height="14" rx="1" /></svg>
            : <PlayIcon size={26} className={ar ? "-scale-x-100" : undefined} />}
        </button>
        <div className="min-w-0 flex-1">
          <div data-testid="voice-preview-wave" role="presentation" onClick={seek}
            className="relative flex h-8 cursor-pointer items-center gap-[2px]">
            {bars.map((h, i) => (
              <span key={i} aria-hidden="true" className="w-[3px] shrink-0 rounded-full transition-colors"
                style={{ height: `${h}px`, background: i / bars.length <= ratio ? "var(--wa-green)" : "var(--wa-text-faint)", opacity: i / bars.length <= ratio ? 1 : 0.45 }} />
            ))}
            <span aria-hidden="true" className="absolute top-1/2 h-3.5 w-3.5 -translate-y-1/2 rounded-full bg-[var(--wa-green)] shadow" style={{ insetInlineStart: `calc(${ratio * 100}% - 7px)` }} />
          </div>
          <div className="flex items-center justify-between text-[12px] tabular-nums text-[color:var(--wa-text-secondary)]">
            <span data-testid="voice-preview-duration" dir="ltr">{formatDuration(position || duration) || "0:00"}</span>
            <span>{ar ? "رسالة صوتية" : "Voice message"}</span>
          </div>
        </div>
        <button type="button" onClick={cycleSpeed} data-testid="voice-preview-speed"
          aria-label={ar ? "سرعة التشغيل" : "Playback speed"} title={ar ? "سرعة التشغيل" : "Playback speed"}
          className="inbox-press shrink-0 rounded-full bg-[var(--wa-bg-hover)] px-2 py-1 text-[12px] font-semibold tabular-nums text-[color:var(--wa-text)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
          {speed}×
        </button>
      </div>
      {failed && <p role="alert" className="mt-2 text-[12.5px] text-[color:var(--wa-danger)]">{ar ? "تعذر تشغيل التسجيل هنا، لكنه ما زال قابلًا للإرسال." : "This recording cannot play here, but it can still be sent."}</p>}
      {error && (
        <div role="alert" data-testid="attach-error" className="mt-2 flex items-start gap-3 rounded-lg bg-[var(--wa-danger-bg)] px-3 py-2 text-[13px] text-[color:var(--wa-danger-text)]">
          <AlertIcon size={16} className="mt-0.5 shrink-0" /><span className="flex-1">{error}</span>
        </div>
      )}
      <div className="mt-3 flex items-center gap-2">
        <button type="button" onClick={onCancel} disabled={busy} data-testid="attach-cancel"
          className="rounded-full px-4 py-2 text-[14px] font-medium text-[color:var(--wa-danger)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-danger)] disabled:opacity-50">
          {ar ? "حذف" : "Delete"}
        </button>
        <span className="flex-1 text-[12px] text-[color:var(--wa-text-secondary)]">
          {ar ? "الصوتية بتتبعت من غير تعليق — واتساب لا يقبل تعليقًا عليها." : "Voice notes send without a caption — WhatsApp does not accept one."}
        </span>
        <button type="button" onClick={() => { if (!busy) onSend?.(""); }} disabled={busy}
          aria-label={busy ? (ar ? "جارٍ الرفع" : "Uploading") : (ar ? "إرسال" : "Send")} data-testid="attach-send"
          className="inbox-press grid h-12 w-12 shrink-0 place-items-center rounded-full bg-[var(--wa-green)] text-white shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)] focus-visible:ring-offset-2 disabled:opacity-60">
          {busy ? <span className="h-5 w-5 animate-spin rounded-full border-2 border-white border-t-transparent" aria-hidden="true" /> : <SendIcon size={24} className={ar ? "-scale-x-100" : undefined} />}
        </button>
      </div>
    </div>
  );
}

/**
 * What the agent is about to send, shown before anything reaches the customer:
 * the picture or video itself, or the document's name and size, with a caption
 * where WhatsApp allows one. The file is uploaded only when Send is pressed, so
 * cancelling costs nothing and a file is never stored that was not sent.
 */
export default function AttachPreview({ file, kind, onSend, onCancel, busy = false, error = "", lang = "ar", audioUrl = null }) {
  const w = WORDS[lang] || WORDS.en;
  const [caption, setCaption] = useState("");
  const ref = useRef(null);
  const url = useMemo(() => audioUrl || (file && (kind === "image" || kind === "sticker" || kind === "video" || kind === "audio") ? URL.createObjectURL(file) : null), [file, kind, audioUrl]);
  useEffect(() => () => { if (url && !audioUrl) URL.revokeObjectURL(url); }, [url, audioUrl]);
  useEffect(() => { ref.current?.focus(); }, []);

  if (kind === "audio") {
    return <VoicePreview file={file} url={url} busy={busy} error={error} lang={lang} onSend={onSend} onCancel={onCancel} />;
  }
  const allowed = canCaption(kind);
  const tooLong = caption.length > CAPTION_MAX;
  const submit = () => { if (!busy && !tooLong) onSend?.(allowed ? caption.trim() : ""); };

  return (
    <div role="dialog" aria-modal="true" aria-label={w.title} data-testid="attach-preview" dir={lang === "ar" ? "rtl" : "ltr"}
      className="absolute inset-0 z-40 flex flex-col bg-[var(--wa-bg-input)]"
      onKeyDown={(e) => { if (e.key === "Escape" && !busy) onCancel?.(); }}>
      <div className="flex items-center gap-3 bg-[var(--wa-header)] px-3 py-3 text-white">
        <button type="button" onClick={onCancel} disabled={busy} aria-label={w.cancel} data-testid="attach-cancel"
          className="grid h-9 w-9 place-items-center rounded-full hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white disabled:opacity-50"><CloseIcon size={22} /></button>
        <div className="min-w-0 flex-1 truncate text-[16px]" dir="auto">{file?.name || w.audio}</div>
      </div>

      <div className="grid min-h-0 flex-1 place-items-center overflow-auto p-4">
        {kind === "image" && url && <img src={url} alt={file?.name || ""} data-testid="preview-image" className="max-h-full max-w-full rounded-lg object-contain shadow" />}
        {kind === "sticker" && url && <img src={url} alt={w.sticker} data-testid="preview-sticker" className="h-40 w-40 object-contain" />}
        {kind === "video" && url && <video src={url} controls data-testid="preview-video" className="max-h-full max-w-full rounded-lg shadow" />}
        {kind === "audio" && url && <audio src={url} controls data-testid="preview-audio" className="w-full max-w-sm" />}
        {kind === "document" && (
          <div data-testid="preview-document" className="flex w-72 flex-col items-center gap-3 rounded-xl bg-[var(--wa-bg-panel)] p-8 text-center shadow">
            <FileIcon size={64} className="text-[var(--wa-attach-doc)]" />
            <div dir="auto" className="w-full break-words text-[15px] text-[color:var(--wa-text)]">{file?.name}</div>
            <div className="text-[13px] text-[color:var(--wa-text-secondary)]">{fileSizeLabel(file?.size || 0)}</div>
          </div>
        )}
      </div>

      {error && (
        <div role="alert" data-testid="attach-error" className="mx-3 mb-2 flex items-start gap-3 rounded-lg bg-[var(--wa-danger-bg)] px-3 py-2 text-[13px] text-[color:var(--wa-danger-text)]">
          <AlertIcon size={16} className="mt-0.5 shrink-0" /><span className="flex-1">{error}</span>
        </div>
      )}

      <div dir="ltr" className="flex items-end gap-3 px-3 pb-3">
        <div className="min-w-0 flex-1">
          <input ref={ref} dir="auto" value={caption} onChange={(e) => setCaption(e.target.value)} disabled={!allowed || busy}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }}
            placeholder={allowed ? w.caption : w.noCaption} aria-label={w.caption} data-testid="attach-caption" aria-invalid={tooLong || undefined}
            className="block w-full rounded-lg border-0 bg-[var(--wa-bg-input)] px-3 py-[11px] text-[15px] text-[color:var(--wa-text)] placeholder:text-[color:var(--wa-text-secondary)] focus:outline-none disabled:bg-[var(--wa-bg-chip)]" />
          {tooLong && <div data-testid="attach-caption-over" className="px-1 pt-0.5 text-end text-[12px] text-[color:var(--wa-danger)]">{w.over} ({caption.length}/{CAPTION_MAX})</div>}
        </div>
        <button type="button" onClick={submit} disabled={busy || tooLong} aria-label={busy ? w.uploading : error ? w.retry : w.send} title={busy ? w.uploading : w.send} data-testid="attach-send"
          className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-[var(--wa-green)] text-white shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)] focus-visible:ring-offset-2 disabled:opacity-60">
          {busy ? <span className="h-5 w-5 animate-spin rounded-full border-2 border-white border-t-transparent" aria-hidden="true" /> : <SendIcon size={24} className={lang === "ar" ? "-scale-x-100" : undefined} />}
        </button>
      </div>
    </div>
  );
}
