/** The conversation scroll — user turns right, assistant turns left (RTL-aware
 *  via the document direction). Assistant turns carry the FIHRIST avatar, a
 *  timestamp, validated render blocks, and the honest thinking state (no fake
 *  streaming). Failed turns keep their retry button. */

import React from "react";
import Markdown from "react-markdown";
import { Check, Copy, Mic, RotateCcw } from "lucide-react";
import Logo from "@/components/dashboard/Logo";
import BlockRenderer from "@/components/salesAssistant/BlockRenderer";
import TracePanel from "@/components/salesAssistant/TracePanel";
import { traceSteps } from "@/components/salesAssistant/traceView";
import { generatingRow, stepsOf, withoutUnfinished } from "@/components/salesAssistant/progressSteps";
import { useFormatters } from "@/lib/dates";
import { useT } from "@/lib/i18n";
import { memoryUpdatedOf } from "@/lib/agentSettings";

/** A failed turn in the owner's words, not the raw error code: `run_failed`
 *  is the only code the server produces, and anything else falls back to the
 *  same plain line instead of a snake_case badge. */
export function turnErrorText(code, t) {
  if (typeof code === "string" && code) {
    return t(`salesAssistant.turnError.${code}`, t("salesAssistant.turnError.unknown"));
  }
  return t("salesAssistant.turnError.run_failed");
}

/** Lines of a finished call the server never saved into the thread. A line
 *  counts as saved when a message in the thread carries the same role and
 *  text; everything else stays on screen marked "not saved" instead of
 *  vanishing when the call ends. */
export function unsavedLiveLines(lines, messages) {
  const saved = new Set(
    (Array.isArray(messages) ? messages : []).map((m) => {
      const text =
        m?.structured_content?.find?.((b) => b?.type === "text")?.body ?? m?.content ?? "";
      return `${m?.role ?? ""}:${typeof text === "string" ? text.trim() : ""}`;
    }),
  );
  return (Array.isArray(lines) ? lines : []).filter(
    (line) =>
      line &&
      typeof line.text === "string" &&
      line.text.trim() &&
      !saved.has(`${line.role === "assistant" ? "assistant" : "user"}:${line.text.trim()}`),
  );
}

/** Plain-text copy of a whole turn: the prose plus KPI/findings/chart
 *  figures, so copying an answer does not silently drop its numbers. */
export function copyTextOf(message, textBody) {
  const lines = [textBody].filter(Boolean);
  for (const b of message?.structured_content ?? []) {
    if (b?.type === "kpi") lines.push(`${b.label ?? b.metric ?? ""}: ${b.value ?? ""}`.trim());
    else if (b?.type === "findings") {
      for (const f of b.items ?? []) if (f?.statement) lines.push(`- ${f.statement}`);
    } else if (b?.type === "chart" || b?.type === "metric_chart") {
      if (b.title) lines.push(b.title);
      for (const pt of b.points ?? b.series ?? b.rows ?? []) {
        lines.push(`${pt.label ?? pt.name ?? ""}: ${pt.value ?? ""}`.trim());
      }
    } else if (b?.type === "notice" && b.message) lines.push(b.message);
  }
  return lines.join("\n");
}

function CopyButton({ text }) {
  const t = useT();
  const [copied, setCopied] = React.useState(false);
  const [failed, setFailed] = React.useState(false);
  return (
    <button
      type="button"
      title={t("salesAssistant.copy")}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          setFailed(true);
          setTimeout(() => setFailed(false), 2000);
        }
      }}
      className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11.5px] text-muted-foreground hover:bg-surface hover:text-foreground transition-colors"
    >
      {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      {failed ? t("salesAssistant.copyFailed") : copied ? t("salesAssistant.copied") : t("salesAssistant.copy")}
    </button>
  );
}

/** The wait indicator. With nothing recorded yet it is the three dots it always was. As the server
 *  records what the assistant has really started, each line is listed above the dots; the newest
 *  one is the one in progress and the earlier ones are done. Nothing here is invented: a line
 *  appears only when the server wrote it. */
function Thinking({ steps = [], trace = null }) {
  const t = useT();
  const lastIndex = steps.length - 1;
  // with a measured timeline, it replaces the plain lines: each step with its seconds, and each
  // finished round opens to what the model thought
  const timed = traceSteps(trace).length > 0;
  return (
    <div
      data-testid="assistant-pending"
      role="status"
      aria-live="polite"
      aria-atomic="false"
      className="space-y-4 py-1"
    >
      {timed && <TracePanel trace={trace} live />}
      {!timed && steps.length > 0 && (
        <ul data-testid="assistant-steps" className="space-y-1">
          {steps.map((line, i) => (
            <li
              key={line}
              data-testid="assistant-step"
              data-done={i < lastIndex ? "true" : "false"}
              className={`flex items-center gap-3 text-[12.5px] animate-fade-in ${
                i < lastIndex ? "text-muted-foreground/70" : "text-foreground"
              }`}
            >
              {i < lastIndex ? (
                <Check className="h-3.5 w-3.5 shrink-0 text-primary/70" />
              ) : (
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary animate-pulse" />
              )}
              <span>{line}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-center gap-3">
        <span className="inline-flex gap-1">
          <span className="h-1.5 w-1.5 rounded-full bg-primary/70 animate-bounce [animation-delay:-0.25s]" />
          <span className="h-1.5 w-1.5 rounded-full bg-primary/70 animate-bounce [animation-delay:-0.15s]" />
          <span className="h-1.5 w-1.5 rounded-full bg-primary/70 animate-bounce" />
        </span>
        <span className="text-[12.5px] text-muted-foreground">
          {steps.length > 0 ? t("salesAssistant.composing") : "…"}
        </span>
      </div>
    </div>
  );
}

export default function MessageList({ messages, outgoing, pending, streaming, onRetry, retrying = false, liveTranscript = null, memoryNotices = {}, onChip }) {
  const t = useT();
  const { ago } = useFormatters();
  // The answer the server is still writing is drawn ONCE, by the wait indicator, with the steps the
  // server has recorded for it. Left in the list as well it would show the same answer twice.
  const live = generatingRow(messages);
  const steps = stepsOf(live);
  // The API lists newest first (it pages backwards). A chat reads oldest to newest, so the order is
  // fixed here by the turn number, whatever order the list arrives in.
  const items = [...withoutUnfinished(messages)].sort(
    (a, b) => (a.sequence_no ?? 0) - (b.sequence_no ?? 0),
  );
  if (outgoing) {
    items.push({ id: "outgoing", role: "user", status: "completed", content: outgoing });
  }
  if (pending) {
    // البثّ: أول ما الحروف تبدأ تنزل، السطر ده بيبقى الرد نفسه مش مؤشر انتظار — القارئ
    // بيشوف الكلام بيتكتب زي ChatGPT، وإطار done بيستبدله بالرسالة المخزّنة لو اتصلحت.
    items.push({
      id: "pending",
      role: "assistant",
      status: streaming ? "streaming" : "generating",
      content: streaming ?? "",
      steps,
      trace: live?.trace ?? null,
    });
  }
  return (
    <div
      data-testid="assistant-column"
      role="log"
      aria-live="polite"
      aria-relevant="additions"
      aria-label={t("salesAssistant.logLabel")}
      className="space-y-4"
    >
      {items.map((m) => {
        const isUser = m.role === "user";
        const isStreaming = m.status === "streaming" && !!m.content;
        const isGenerating = !isStreaming && (m.status === "generating" || m.status === "pending");
        const isFailed = m.status === "failed";
        const isVoice = m.modality === "live_voice";
        // The turn's memory notice: carried on the message itself when the server
        // returns it, or captured from the turn response by the page.
        const memoryItems = memoryUpdatedOf(m).length > 0 ? memoryUpdatedOf(m) : (memoryNotices?.[m.id] ?? []);
        const textBody =
          m.structured_content?.find?.((b) => b?.type === "text")?.body ?? m.content ?? "";
        return (
          <div key={m.id} className={`flex gap-3 animate-fade-in ${isUser ? "justify-end" : "justify-start"}`}>
            {!isUser && (
              <span className="mt-1 shrink-0">
                <Logo size={28} />
              </span>
            )}
            <div className={isUser ? "flex min-w-0 max-w-[85%] flex-col items-end" : "min-w-0 flex-1"}>
              <div
                data-testid={isUser ? "user-message" : "assistant-message"}
                className={
                  isUser
                    ? "rounded-3xl bg-surface px-4 py-2.5 text-foreground"
                    : "min-w-0 py-1"
                }
              >
                {isUser ? (
                  <>
                    {m.author_name ? (
                      <p data-testid="user-message-author" className="text-[11px] font-medium text-muted-foreground">{m.author_name}</p>
                    ) : null}
                    <p dir="auto" className="text-[13.5px] leading-6 whitespace-pre-wrap break-words">{m.content}</p>
                  </>
                ) : isStreaming ? (
                  <p
                    dir="auto"
                    data-testid="assistant-streaming"
                    className="text-[13.5px] leading-7 whitespace-pre-wrap break-words"
                  >
                    {m.content}
                    <span className="ml-0.5 inline-block h-3.5 w-[2px] animate-pulse bg-foreground/60 align-middle" />
                    <span data-testid="assistant-streaming-draft" className="block text-[11px] text-muted-foreground/80">
                      {t("salesAssistant.streamingDraft")}
                    </span>
                  </p>
                ) : isGenerating ? (
                  <Thinking steps={m.steps ?? []} trace={m.trace ?? null} />
                ) : isFailed ? (
                  <div className="space-y-4">
                    <p data-testid="assistant-turn-error" className="text-[12.5px] leading-6 text-destructive">
                      {turnErrorText(m.error_code, t)}
                    </p>
                    <div>
                      <button
                        type="button"
                        data-testid="assistant-retry"
                        disabled={retrying}
                        onClick={() => onRetry?.(m)}
                        className="inline-flex items-center gap-3 rounded-xl border border-border px-3 py-1.5 text-[12.5px] font-medium hover:bg-surface transition-colors disabled:opacity-50"
                      >
                        <RotateCcw className={`h-3.5 w-3.5 ${retrying ? "animate-spin" : ""}`} />
                        {retrying ? t("salesAssistant.retrying") : t("salesAssistant.retry")}
                      </button>
                    </div>
                  </div>
                ) : (
                  <div dir="auto" className="space-y-4">
                    <TracePanel trace={m.trace} />
                    <Markdown
                      components={{
                        p: ({ children }) => <p className="text-[13.5px] leading-7">{children}</p>,
                        strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
                        a: ({ href, children }) => (
                          <a href={href} target="_blank" rel="noreferrer noopener"
                            className="font-medium text-primary underline underline-offset-2">
                            {children}
                          </a>
                        ),
                        // External images never auto-load (tracking/privacy):
                        // the link is there for the owner to open deliberately.
                        img: ({ src, alt }) => (
                          <a href={src} target="_blank" rel="noreferrer noopener"
                            className="font-medium text-primary underline underline-offset-2">
                            {alt || src}
                          </a>
                        ),
                        h1: ({ children }) => <h3 className="text-[15px] font-bold">{children}</h3>,
                        h2: ({ children }) => <h3 className="text-[14.5px] font-bold">{children}</h3>,
                        h3: ({ children }) => <h4 className="text-[13.5px] font-bold">{children}</h4>,
                        ul: ({ children }) => <ul className="list-disc space-y-1 ps-5 text-[13.5px] leading-7">{children}</ul>,
                        ol: ({ children }) => <ol className="list-decimal space-y-1 ps-5 text-[13.5px] leading-7">{children}</ol>,
                        blockquote: ({ children }) => (
                          <blockquote className="border-s-2 border-border ps-3 text-muted-foreground">{children}</blockquote>
                        ),
                        pre: ({ children }) => (
                          <pre className="overflow-x-auto rounded-xl bg-surface p-3 text-[12px] leading-6" dir="ltr">{children}</pre>
                        ),
                        code: ({ children }) => (
                          <code className="rounded bg-surface px-1 text-[12px]">{children}</code>
                        ),
                        table: ({ children }) => (
                          <div className="overflow-x-auto rounded-xl border border-border">
                            <table className="w-full text-[12.5px] [&_th]:bg-surface [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:text-start [&_td]:px-2.5 [&_td]:py-1.5 [&_td]:border-t [&_td]:border-border">
                              {children}
                            </table>
                          </div>
                        ),
                      }}
                    >
                      {textBody}
                    </Markdown>
                    <BlockRenderer blocks={m.structured_content} onChip={onChip} />
                    {isVoice ? (
                      <p data-testid="assistant-voice-note" className="text-[11px] text-muted-foreground/80">
                        {t("salesAssistant.transcriptNote")}
                      </p>
                    ) : null}
                    {memoryItems.length > 0 ? (
                      <div
                        data-testid="assistant-memory-updated"
                        className="flex items-start gap-3 rounded-xl bg-primary/5 px-3 py-2 text-[12px] leading-6 text-foreground/80"
                      >
                        <span aria-hidden className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-primary" />
                        <span>
                          <span className="font-medium">{t("salesAssistant.memoryUpdated")}</span>
                          {memoryItems.map((item) => (
                            <span key={item.id} className="block text-muted-foreground">
                              {item.content}
                            </span>
                          ))}
                        </span>
                      </div>
                    ) : null}
                  </div>
                )}
              </div>
              {!isGenerating && (
                <div className={`mt-1 flex items-center gap-3 px-1 ${isUser ? "justify-end" : ""}`}>
                  <span className="text-[10.5px] text-muted-foreground/70">{ago(m.created_at)}</span>
                  {isVoice ? (
                    <span
                      data-testid="assistant-voice-marker"
                      className="inline-flex items-center gap-1 rounded-md bg-surface px-1.5 py-0.5 text-[10.5px] font-medium text-muted-foreground"
                    >
                      <Mic className="h-3 w-3" />
                      {t("salesAssistant.voiceMarker")}
                    </span>
                  ) : null}
                  {!isUser && !isFailed && textBody ? <CopyButton text={copyTextOf(m, textBody)} /> : null}
                </div>
              )}
            </div>
          </div>
        );
      })}
      {liveTranscript?.lines?.length || liveTranscript?.interim ? (
        <div data-testid="assistant-live-transcript" aria-live="polite" className="space-y-4">
          {liveTranscript.unsaved ? (
            <p data-testid="assistant-live-unsaved" className="text-[12px] font-medium text-warning">
              {t("salesAssistant.liveNotSaved")}
            </p>
          ) : null}
          {(liveTranscript.lines ?? []).map((line, i) => {
            const lineIsUser = line.role === "user";
            return (
              <div
                key={`live-${i}`}
                data-testid="assistant-live-line"
                className={`flex gap-3 animate-fade-in ${lineIsUser ? "justify-end" : "justify-start"}`}
              >
                {!lineIsUser && (
                  <span className="mt-1 shrink-0">
                    <Logo size={28} />
                  </span>
                )}
                <div className={lineIsUser ? "flex min-w-0 max-w-[85%] flex-col items-end" : "min-w-0 flex-1"}>
                  <div
                    className={
                      lineIsUser
                        ? "rounded-3xl bg-surface px-4 py-2.5 text-foreground"
                        : "min-w-0 py-1"
                    }
                  >
                    <p dir="auto" className="text-[13.5px] leading-6 whitespace-pre-wrap break-words">{line.text}</p>
                    {!lineIsUser && line.blocks?.length ? (
                      <div className="mt-2">
                        <BlockRenderer blocks={line.blocks} />
                      </div>
                    ) : null}
                  </div>
                  <div className={`mt-1 flex items-center gap-3 px-1 ${lineIsUser ? "justify-end" : ""}`}>
                    <span className="inline-flex items-center gap-1 rounded-md bg-surface px-1.5 py-0.5 text-[10.5px] font-medium text-muted-foreground">
                      <Mic className="h-3 w-3" />
                      {t("salesAssistant.voiceMarker")}
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
          {liveTranscript.interim ? (
            <div
              data-testid="assistant-live-interim"
              role="status"
              aria-label={t("salesAssistant.liveInterim")}
              className={`flex gap-3 opacity-60 ${liveTranscript.interim.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div className="max-w-[85%]">
                <p className="mb-1 flex items-center gap-1 px-1 text-[11px] text-muted-foreground">
                  <Mic className="h-3 w-3" />
                  {t("salesAssistant.liveInterim")}
                </p>
                <p dir="auto" className="rounded-3xl bg-surface px-4 py-2.5 text-[13.5px] leading-6 whitespace-pre-wrap break-words">
                  {liveTranscript.interim.text}
                </p>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
