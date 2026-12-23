/** Bottom composer — Enter sends, Shift+Enter newline, auto-grows to ~6 rows,
 *  disabled while a turn runs. The DRAFT lives in the page (keyed by thread
 *  id) so switching threads never loses what the merchant typed.
 *
 *  Two mic buttons, kept deliberately distinct:
 *    - the call button (assistant-call) starts a LIVE voice call with the
 *      assistant — the call itself lives in the app-level VoiceProvider, so
 *      leaving this page never ends it; the floating pill takes over.
 *    - the dictation button (assistant-mic) turns speech into text INSIDE the
 *      box (browser speech recognition, no server). Spoken words never send by
 *      themselves: the owner reads them, fixes them, then sends.
 *  The two must never be conflated: dictation is typing, the call is talking.
 */

import React from "react";
import { ArrowUp, AudioLines, ImagePlus, Mic, Plus, Square, VolumeX, X } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { useVoice } from "@/voice/VoiceProvider";
import { ATTACH_EXTENSIONS, checkAttachment, mergeAttachment } from "./fileAttach";
import {
  dictationState,
  dictationStep,
  isVoiceSupported,
  readResults,
  recognitionLang,
  speechRecognitionCtor,
  voiceErrorKey,
} from "./voiceInput";

/** The call button's label says what a press will do in this state: starting
 *  a call, ending one, or — while the full screen is open — only collapsing
 *  it. One label for two behaviours hid the collapse. */
export function callButtonLabel({ calling, expanded }, t) {
  if (expanded) return t("salesAssistant.callCollapse");
  if (calling) return t("salesAssistant.callStop");
  return t("salesAssistant.callStart");
}

export default function Composer({
  value,
  onChange,
  onSend,
  disabled,
  error,
  threadId,
  focusNonce = 0,
  // A turn is generating in THIS thread: the send button becomes the
  // stop button (same slot, same size — behaviour, not a restyle) and
  // Escape in the box stops it too, like every other chat surface.
  generating = false,
  onStop,
  stoppedNotice = null,
}) {
  const { t, lang } = useI18n();
  const voice = useVoice();
  const ref = React.useRef(null);
  const recRef = React.useRef(null);
  // حالة الإملاء: اللي اتكتب بالإيد، والكلام اللي اتقال، وآخر نص حطناه في الصندوق.
  const dictRef = React.useRef(dictationState(""));
  const valueRef = React.useRef(value);
  valueRef.current = value;
  const [listening, setListening] = React.useState(false);
  const [voiceError, setVoiceError] = React.useState(null);
  const [attachError, setAttachError] = React.useState(null);
  const [photo, setPhoto] = React.useState(null); // {id, imageUrl} uploaded, rides with next send
  const [photoBusy, setPhotoBusy] = React.useState(false);
  const fileRef = React.useRef(null);
  const photoRef = React.useRef(null);
  const supported = isVoiceSupported();
  const calling = voice.calling;
  const callError = voice.callError;

  // A question handed over from elsewhere («اسأل عن ده» on an analytics card)
  // lands prefilled and focused, ready to edit or send — never auto-sent.
  React.useEffect(() => {
    if (focusNonce > 0) ref.current?.focus();
  }, [focusNonce]);

  // auto-grow: the textarea tracks its content height up to a ceiling
  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const stopListening = React.useCallback(() => {
    const rec = recRef.current;
    recRef.current = null;
    if (rec) {
      rec.onend = null;
      try {
        rec.stop();
      } catch {
        /* already stopped */
      }
    }
    setListening(false);
  }, []);

  // Leaving the page releases the microphone. A running turn does NOT:
  // dictating the next question while the assistant works is typing.
  React.useEffect(() => stopListening, [stopListening]);

  const startListening = () => {
    const Ctor = speechRecognitionCtor();
    if (!Ctor) return;
    setVoiceError(null);
    const rec = new Ctor();
    rec.lang = recognitionLang(lang);
    rec.continuous = true;
    rec.interimResults = true;
    dictRef.current = dictationState(valueRef.current ?? "");
    rec.onresult = (e) => {
      const { final, interim } = readResults(e.results, 0);
      // كل نتيجة بتمر على الحالة: الكلام الجديد بيتضاف، واللي اتكتب بالإيد وهو بيتكلم ما بيتمسحش.
      const step = dictationStep(dictRef.current, valueRef.current ?? "", final + interim);
      dictRef.current = step.state;
      onChange(step.text);
    };
    rec.onerror = (e) => {
      const key = voiceErrorKey(e?.error);
      if (key) setVoiceError(key);
      stopListening();
    };
    rec.onend = () => {
      recRef.current = null;
      setListening(false);
    };
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      recRef.current = null;
      setVoiceError("salesAssistant.voiceFailed");
    }
  };

  // A small text file is read here in the browser and its text joins the box (nothing uploads).
  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // the same file can be picked again
    if (!file) return;
    setAttachError(null);
    const verdict = checkAttachment(file);
    if (!verdict.ok) return setAttachError(`salesAssistant.attach.${verdict.reason}`);
    let raw;
    try {
      raw = await file.text();
    } catch {
      return setAttachError("salesAssistant.attach.read");
    }
    const merged = mergeAttachment(valueRef.current, file.name, raw);
    if (!merged.ok) return setAttachError(`salesAssistant.attach.${merged.reason}`);
    onChange(merged.text);
    ref.current?.focus();
  };

  // A photo uploads through the SAME endpoint the voice visual deck uses;
  // the turn carries only its id and the server resolves the picture.
  const onPhoto = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setAttachError(null);
    setPhotoBusy(true);
    try {
      const { uploadPhoto } = await import("@/voice/visual/decks");
      const card = await uploadPhoto(file);
      setPhoto({ id: card.id, imageUrl: card.imageUrl });
    } catch {
      setAttachError("salesAssistant.attach.photoFailed");
    } finally {
      setPhotoBusy(false);
    }
  };

  const toggleMic = () => (listening ? stopListening() : startListening());

  const submit = () => {
    const text = value.trim();
    if (!text || disabled) return;
    stopListening();
    onSend(text, photo?.id ?? null);
    setPhoto(null);
    ref.current?.focus();
  };

  return (
    <div data-testid="assistant-composer" className="w-full shrink-0 bg-background px-3 pb-3 pt-2">
      {error ? (
        <p data-testid="assistant-send-error" role="alert" className="mb-2 px-3 text-center text-[12.5px] text-destructive">
          {error}
        </p>
      ) : null}
      {stoppedNotice ? (
        <p data-testid="assistant-stopped" role="status" className="mb-2 px-3 text-center text-[12.5px] text-muted-foreground">
          {stoppedNotice}
        </p>
      ) : null}
      {voiceError ? (
        <p data-testid="assistant-voice-error" role="alert" className="mb-2 px-3 text-center text-[12.5px] text-destructive">
          {t(voiceError)}
        </p>
      ) : null}
      {attachError ? (
        <p data-testid="assistant-attach-error" role="alert" className="mb-2 px-3 text-center text-[12.5px] text-destructive">
          {t(attachError)}
        </p>
      ) : null}
      <div
        data-testid="assistant-composer-field"
        className={`border rounded-2xl border border-border bg-card shadow-card px-3 pb-2 pt-2 transition-colors ${
          disabled
            ? "border-border opacity-70"
            : listening
              ? "border-primary/50 ring-4 ring-primary/10"
              : "border-border focus-within:border-foreground/25"
        }`}
      >
        {callError ? (
          <p data-testid="assistant-call-error" className="mb-1 text-[11.5px] font-medium text-destructive">
            {callError}
          </p>
        ) : null}
        {photo ? (
          <span data-testid="assistant-photo-chip" className="mb-2 flex items-center gap-3 text-[12px] text-muted-foreground">
            {photo.imageUrl ? <img src={photo.imageUrl} alt="" className="h-10 w-10 rounded-lg object-cover" /> : null}
            {t("salesAssistant.attach.photoReady")}
            <button type="button" onClick={() => setPhoto(null)} aria-label={t("salesAssistant.attach.photoRemove")}
              className="grid h-8 w-8 place-items-center rounded-full hover:bg-surface">
              <X className="h-4 w-4" />
            </button>
          </span>
        ) : null}
        {listening ? (
          <span data-testid="assistant-listening" className="mb-1 flex items-center gap-3 text-[11.5px] font-medium text-primary">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-primary" />
            {t("salesAssistant.listening")}
          </span>
        ) : null}
        <textarea
          ref={ref}
          dir="auto"
          data-testid="assistant-composer-input"
          rows={1}
          value={value}
          aria-label={t("salesAssistant.composerPlaceholder")}
          onChange={(e) => {
            if (attachError) setAttachError(null);
            onChange(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && generating && onStop) {
              e.preventDefault();
              onStop();
              return;
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent?.isComposing && e.keyCode !== 229) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={t("salesAssistant.composerPlaceholder")}
          className="max-h-40 min-h-[28px] w-full resize-none bg-transparent text-[15px] leading-6 outline-none placeholder:text-muted-foreground"
        />
        <div className="mt-1 flex items-center justify-between gap-1">
          <input
            ref={fileRef}
            type="file"
            data-testid="assistant-file-input"
            accept={ATTACH_EXTENSIONS.map((x) => `.${x}`).join(",")}
            onChange={onFile}
            className="hidden"
            tabIndex={-1}
          />
          <input
            ref={photoRef}
            type="file"
            data-testid="assistant-photo-input"
            accept="image/*"
            onChange={onPhoto}
            className="hidden"
            tabIndex={-1}
          />
          <button
            type="button"
            data-testid="assistant-photo"
            onClick={() => photoRef.current?.click()}
            disabled={photoBusy}
            title={t("salesAssistant.attach.photo")}
            aria-label={t("salesAssistant.attach.photo")}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-surface hover:text-foreground disabled:opacity-40"
          >
            <ImagePlus className="h-[18px] w-[18px]" />
          </button>
          <button
            type="button"
            data-testid="assistant-attach"
            onClick={() => fileRef.current?.click()}
            title={t("salesAssistant.attach.button")}
            aria-label={t("salesAssistant.attach.button")}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-surface hover:text-foreground disabled:opacity-40"
          >
            <Plus className="h-[18px] w-[18px]" />
          </button>
          <span className="flex items-center gap-1">
            <button
              type="button"
              data-testid="assistant-call"
              onClick={() => voice.toggleCall(threadId, { expand: true })}
              aria-pressed={calling}
              aria-label={callButtonLabel({ calling, expanded: voice.expanded }, t)}
              title={callButtonLabel({ calling, expanded: voice.expanded }, t)}
              className={`grid h-10 w-10 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-40 ${
                calling ? "bg-destructive/15 text-destructive" : "text-muted-foreground hover:bg-surface hover:text-foreground"
              }`}
            >
              {calling ? <Square className="h-3.5 w-3.5 fill-current" /> : <AudioLines className="h-[18px] w-[18px]" />}
            </button>
            {calling ? (
              <button
                type="button"
                data-testid="assistant-interrupt"
                onClick={() => voice.interrupt()}
                aria-label={t("salesAssistant.callInterrupt")}
                title={t("salesAssistant.callInterrupt")}
                className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-surface hover:text-foreground"
              >
                <VolumeX className="h-[18px] w-[18px]" />
              </button>
            ) : null}
            {supported ? (
              <button
                type="button"
                data-testid="assistant-mic"
                onClick={toggleMic}
                aria-pressed={listening}
                aria-label={listening ? t("salesAssistant.micStop") : t("salesAssistant.micStart")}
                title={listening ? t("salesAssistant.micStop") : t("salesAssistant.micStart")}
                className={`grid h-10 w-10 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-40 ${
                  listening ? "bg-primary/15 text-primary" : "text-muted-foreground hover:bg-surface hover:text-foreground"
                }`}
              >
                {listening ? <Square className="h-3.5 w-3.5 fill-current" /> : <Mic className="h-[18px] w-[18px]" />}
              </button>
            ) : null}
            {generating && onStop ? (
              <button
                type="button"
                data-testid="assistant-stop"
                onClick={onStop}
                title={t("salesAssistant.stopGenerating")}
                aria-label={t("salesAssistant.stopGenerating")}
                className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground shadow-sm transition-all hover:opacity-90 active:scale-95"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
              </button>
            ) : (
              <button
                type="button"
                data-testid="assistant-send"
                onClick={submit}
                disabled={disabled || !value.trim() || value.length > 4000}
                title={t("salesAssistant.send")}
                aria-label={t("salesAssistant.send")}
                className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground shadow-sm transition-all hover:opacity-90 active:scale-95 disabled:opacity-30"
              >
                <ArrowUp className="h-[18px] w-[18px]" />
              </button>
            )}
          </span>
        </div>
      </div>
      <p className="mt-2.5 px-1 text-center text-[11px] text-muted-foreground/70">
        {t("salesAssistant.composerHint")}
        {value.length > 3500 ? (
          <span className={value.length > 4000 ? "font-semibold text-destructive" : ""}>
            {" "}· {value.length}/4000
          </span>
        ) : null}
      </p>
    </div>
  );
}
