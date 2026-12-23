import React from "react";
import { bm, useBmLang } from "../i18n";
import Markdown from "react-markdown";
import { RotateCcw } from "lucide-react";
import DecisionCard from "./DecisionCard";
import { formatTime, isBrainOffMessage, systemNoticeLabel } from "./chatModel";

/**
 * The conversation column: merchant bubbles, plain assistant text with
 * markdown, structured cards inline. No side panels, no stats cards, no
 * context overlay. External images never auto-load (tracking/privacy) —
 * same rule as the FIHRIST agent message list.
 */

const markdownComponents = {
  p: ({ children }) => <p className="text-[15px] leading-7">{children}</p>,
  strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="font-medium text-primary underline underline-offset-2"
    >
      {children}
    </a>
  ),
  img: ({ src, alt }) => (
    <a
      href={src}
      target="_blank"
      rel="noreferrer noopener"
      className="font-medium text-primary underline underline-offset-2"
    >
      {alt || src}
    </a>
  ),
  h1: ({ children }) => <h3 className="text-base font-bold">{children}</h3>,
  h2: ({ children }) => <h3 className="text-[15px] font-bold">{children}</h3>,
  h3: ({ children }) => <h4 className="text-[15px] font-bold">{children}</h4>,
  ul: ({ children }) => (
    <ul className="list-disc space-y-1 ps-5 text-[15px] leading-7">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal space-y-1 ps-5 text-[15px] leading-7">{children}</ol>
  ),
  blockquote: ({ children }) => (
    <blockquote className="border-s-2 border-border ps-3 text-muted-foreground">
      {children}
    </blockquote>
  ),
  pre: ({ children }) => (
    <pre className="overflow-x-auto rounded-xl bg-surface p-3 text-xs leading-6" dir="ltr">
      {children}
    </pre>
  ),
  code: ({ children }) => <code className="rounded bg-surface px-1 text-xs">{children}</code>,
  table: ({ children }) => (
    <div className="overflow-x-auto rounded-xl border border-border">
      <table className="w-full text-[13px] [&_td]:border-t [&_td]:border-border [&_td]:px-2.5 [&_td]:py-1.5 [&_th]:bg-surface [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:text-start">
        {children}
      </table>
    </div>
  ),
};

function MessageRow({ message, cardBusy, onRetry, decidedCards, confirmedCards, ...cardHandlers }) {
  const lang = useBmLang();
  const isMerchant = message.role === "merchant";
  const brainOff = !isMerchant && isBrainOffMessage(message);
  const noticeLabel = systemNoticeLabel(message, lang);
  return (
    <div
      className={isMerchant ? "flex flex-col items-start" : "flex flex-col items-stretch"}
      data-testid={isMerchant ? "bm-message-merchant" : "bm-message-assistant"}
    >
      {message.body ? (
        isMerchant ? (
          <div className="max-w-[85%] rounded-3xl bg-surface px-4 py-2.5 text-foreground sm:max-w-[75%]">
            <p dir="auto" className="whitespace-pre-wrap break-words text-[15px] leading-7">
              {message.body}
            </p>
          </div>
        ) : (
          <div dir="auto" className="min-w-0 space-y-3 py-1 text-foreground">
            <Markdown components={markdownComponents}>{message.body}</Markdown>
          </div>
        )
      ) : null}

      {(message.cards || []).length > 0 ? (
        <div className="mt-2 w-full max-w-xl space-y-2">
          {message.cards.map((card, index) => (
            <DecisionCard
              key={index}
              card={card}
              busy={cardBusy}
              decided={decidedCards?.has(
                `${card.spec_id}:${card.revision}:${card.spec_hash}`,
              )}
              confirmed={confirmedCards?.has(card.confirmation_token)}
              {...cardHandlers}
            />
          ))}
        </div>
      ) : null}

      {message.created_at || message.status === "pending" || noticeLabel
        || message.status === "failed" || message.status === "stopped" ? (
      <div className="flex flex-wrap items-center gap-2 px-1 pt-1 text-[11px] leading-4 text-muted-foreground">
        {message.created_at ? <span>{formatTime(message.created_at, lang)}</span> : null}
        {message.status === "pending" ? <span>{bm(lang, "جارٍ الإرسال…", "Sending…")}</span> : null}
        {message.status === "stopped" ? (
          <span data-testid="bm-message-stopped">
            {bm(lang, "توقّفت عن الانتظار — قد يصل الرد ويظهر في المحادثة بعد قليل.", "You stopped waiting — the answer may still land in this conversation shortly.")}
          </span>
        ) : null}
        {noticeLabel ? (
          <span
            className="rounded-md bg-surface px-1.5 py-0.5"
            data-testid={brainOff ? "bm-brain-off-note" : "bm-system-notice-note"}
          >
            {noticeLabel}
          </span>
        ) : null}
        {message.status === "failed" ? (
          <>
            <span className="text-destructive">
              {isMerchant ? bm(lang, "لم تُرسل الرسالة.", "The message was not sent.") : bm(lang, "لم يكتمل الرد.", "The reply did not complete.")}
            </span>
            <button
              type="button"
              onClick={() => onRetry?.(message)}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1 font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-2"
              data-testid="bm-message-retry"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
{bm(lang, "حاول مرة أخرى", "Try again")}
</button>
          </>
        ) : null}
      </div>
      ) : null}
    </div>
  );
}

export default function MessageList({
  messages,
  loading,
  sending,
  hasMore,
  loadingOlder,
  onLoadOlder,
  onRetry,
  cardBusy,
  brainConfigured,
  decidedCards,
  confirmedCards,
  ...cardHandlers
}) {
  const lang = useBmLang();
  const scrollRef = React.useRef(null);
  const stickRef = React.useRef(true);
  const lastCountRef = React.useRef(0);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  };

  // Stick to the bottom for new turns when the merchant is already near
  // it; never yank the view while they read older messages. Loading an
  // older page keeps position (count grows at the top, not the bottom).
  React.useEffect(() => {
    const el = scrollRef.current;
    const grew = messages.length > lastCountRef.current;
    lastCountRef.current = messages.length;
    if (el && grew && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  return (
    <div
      ref={scrollRef}
      onScroll={onScroll}
      className="min-h-0 flex-1 overflow-y-auto"
      data-testid="bm-message-scroll"
    >
      <div
        className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-3 py-5 sm:px-4"
        aria-live="polite"
        aria-label={bm(lang, "محادثة التسويق", "Marketing chat")}
      >
        {hasMore ? (
          <div className="text-center">
            <button
              type="button"
              onClick={onLoadOlder}
              disabled={loadingOlder}
              className="min-h-11 rounded-xl border border-border bg-card px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-2 disabled:opacity-50"
              data-testid="bm-load-older"
            >
              {loadingOlder ? bm(lang, "جارٍ التحميل…", "Loading…") : bm(lang, "عرض رسائل أقدم", "Show older messages")}
            </button>
          </div>
        ) : null}

        {loading ? (
          <p className="py-10 text-center text-sm text-muted-foreground">{bm(lang, "جارٍ تحميل المحادثة…", "Loading the conversation…")}</p>
        ) : messages.length === 0 ? (
          <div className="py-14 text-center" data-testid="bm-chat-empty">
            <h2 className="text-lg font-semibold text-foreground">{bm(lang, "اطلب من وكيل التسويق", "Ask the marketing agent")}</h2>
            <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-muted-foreground">
{bm(lang, "اكتب طلبك بكلماتك المعتادة — فكرة، منشور، حملة. ما يُجهَّز يمر على مراجعتك أولًا، والمحادثة لا تنشر ولا توافق بدلًا منك.", "Write your request in your usual words — an idea, a post, a campaign. What is prepared passes your review first, and the chat never publishes or approves instead of you.")}
</p>
            {brainConfigured === false ? (
              <p
                className="mx-auto mt-3 max-w-md rounded-xl border border-warning/40 bg-warning/10 px-3 py-2 text-sm"
                data-testid="bm-brain-off-empty"
                role="note"
              >
{bm(lang, "عقل التسويق غير مفعّل بعد في هذه البيئة — يمكنك كتابة طلبك وسيُسجَّل في المحادثة، لكن لا رد ولا تجهيز حتى يُفعَّل.", "The marketing brain is not activated in this environment yet — you can write your request and it will be recorded in the conversation, but there is no reply or preparation until it is activated.")}
</p>
            ) : null}
          </div>
        ) : (
          messages.map((message) => (
            <MessageRow
              key={message.id}
              message={message}
              cardBusy={cardBusy}
              onRetry={onRetry}
              decidedCards={decidedCards}
              confirmedCards={confirmedCards}
              {...cardHandlers}
            />
          ))
        )}

        {sending ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <span className="h-2 w-2 animate-pulse rounded-full bg-muted-foreground" aria-hidden="true" />
{bm(lang, "جارٍ تجهيز الرد…", "Preparing the reply…")}
</p>
        ) : null}
      </div>
    </div>
  );
}
