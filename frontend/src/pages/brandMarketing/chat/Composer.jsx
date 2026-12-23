import React from "react";
import { bm, useBmLang } from "../i18n";
import { ArrowUp, Square, X } from "lucide-react";
import { MAX_MESSAGE_LENGTH, contextLabel } from "./chatModel";

/**
 * Pinned multiline composer. Enter sends, Shift+Enter adds a line.
 * The selected element rides as a small human chip inside the composer
 * (clearable in one tap) — never an overlay banner above the chat and
 * never a raw kind/id. Attach/mic are omitted until media/voice scope
 * opens; there is no model picker and no intent chip row.
 */
export default function Composer({
  value,
  onChange,
  onSend,
  sending,
  disabled,
  disabledReason,
  context,
  onClearContext,
  mode,
  brainConfigured,
  focusSignal = 0,
  // While a turn generates, send becomes stop (same slot/size).
  onStop,
}) {
  const lang = useBmLang();
  const ref = React.useRef(null);

  React.useEffect(() => {
    if (focusSignal > 0) ref.current?.focus();
  }, [focusSignal]);

  // Auto-grow to ~6 rows, then scroll inside the box.
  React.useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const overLimit = value.length > MAX_MESSAGE_LENGTH;
  const canSend = !disabled && !sending && value.trim().length > 0 && !overLimit;
  const chipLabel = contextLabel(context, lang);

  const onKeyDown = (event) => {
    if (event.key === "Escape" && sending && onStop) {
      event.preventDefault();
      onStop();
      return;
    }
    if (event.key !== "Enter" || event.shiftKey) return;
    // IME composition (Arabic keyboards included): Enter confirms the
    // candidate, it must not send half a word.
    if (event.nativeEvent?.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    if (canSend) onSend();
  };

  return (
    <div className="shrink-0 px-3 pb-3 pt-1 sm:px-4 sm:pb-4">
      <div className="mx-auto w-full max-w-3xl">
        {mode === "shadow" ? (
          <p className="pb-2 text-center text-xs leading-5 text-muted-foreground" role="note">
{bm(lang, "وضع تجريبي — نجهّز ونراجع فقط، لا نشر ولا جدولة فعلية.", "Trial mode — we prepare and review only, no real publishing or scheduling.")}
</p>
        ) : null}
        {brainConfigured === false ? (
          <p
            className="pb-2 text-center text-xs leading-5 text-warning"
            role="note"
            data-testid="bm-brain-off-composer"
          >
{bm(lang, "عقل التسويق غير مفعّل بعد — ستُسجَّل رسالتك في المحادثة دون رد أو تجهيز.", "The marketing brain is not activated yet — your message will be recorded in the conversation with no reply or preparation.")}
</p>
        ) : null}
        <div
          className="rounded-3xl border border-border bg-card shadow-sm transition-shadow focus-within:shadow-md"
          data-testid="bm-composer"
        >
          {chipLabel ? (
            <div className="flex flex-wrap items-center gap-2 px-3 pt-2.5">
              <span
                className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-surface py-1 pe-1.5 ps-3 text-xs text-foreground"
                data-testid="bm-context-chip"
              >
                <span dir="auto" className="truncate">
{bm(lang, "الحديث عن:", "Talking about:")} {chipLabel}
                </span>
                <button
                  type="button"
                  onClick={onClearContext}
                  aria-label={bm(lang, "إزالة التحديد والحديث بشكل عام", "Clear the selection and talk in general")}
                  className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-background hover:text-foreground focus-visible:outline-2"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </span>
            </div>
          ) : null}
          <div className="flex items-end gap-2 p-2">
            <textarea
              ref={ref}
              value={value}
              onChange={(event) => onChange(event.target.value)}
              onKeyDown={onKeyDown}
              rows={1}
              dir="auto"
              disabled={disabled}
              placeholder={bm(lang, "اكتب طلبك للتسويق…", "Write your marketing request…")}
              aria-label={bm(lang, "رسالة إلى محادثة التسويق", "Message to the marketing chat")}
              data-testid="bm-composer-input"
              className="max-h-40 min-h-11 min-w-0 flex-1 resize-none bg-transparent px-2 py-2.5 text-[15px] leading-6 text-foreground outline-none placeholder:text-muted-foreground disabled:opacity-60"
            />
            {sending && onStop ? (
              <button
                type="button"
                onClick={onStop}
                aria-label={bm(lang, "إيقاف توليد الرد", "Stop generating")}
                title={bm(lang, "إيقاف توليد الرد", "Stop generating")}
                data-testid="bm-composer-stop"
                className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-foreground text-background transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                <Square className="h-4 w-4 fill-current" aria-hidden="true" />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => canSend && onSend()}
                disabled={!canSend}
                aria-label={bm(lang, "إرسال", "Send")}
                data-testid="bm-composer-send"
                className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-foreground text-background transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-30"
              >
                <ArrowUp className="h-5 w-5 -scale-x-100" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
        <div className="flex items-center justify-between gap-3 px-2 pt-1.5 text-[11px] leading-4 text-muted-foreground">
          <span>{disabled && disabledReason ? disabledReason : bm(lang, "Enter للإرسال — Shift+Enter لسطر جديد", "Enter to send — Shift+Enter for a new line")}</span>
          {value.length > MAX_MESSAGE_LENGTH - 400 ? (
            <span className={overLimit ? "font-semibold text-destructive" : ""} dir="ltr">
              {value.length}/{MAX_MESSAGE_LENGTH}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}
