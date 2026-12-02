/** "Steps for N s": what the answer actually did, each step showing the source it read, the clock
 *  time it ran at and how it ended, plus why the answer took what it took.
 *
 *  The model's own thinking is never part of this: the server strips every reasoning field before
 *  the trace leaves it (backend chat/trace_view.py), so the panel renders the safe execution log
 *  instead. While the answer is written it is open and live; once done it folds into one line above
 *  the reply. All logic is in traceView.js. */
import React, { useEffect, useState } from "react";
import { Check, ChevronDown, Clock, Database, PenLine, Sparkles, X } from "lucide-react";
import { useT } from "@/lib/i18n";
import {
  clockTime,
  executionSteps,
  seconds,
  sourceText,
  statusText,
  stepText,
  thinkingMs,
  traceSummary,
} from "./traceView";

function StepIcon({ step }) {
  const cls = "h-3.5 w-3.5 shrink-0";
  if (step.status === "running") return <span className="mx-[3px] h-2 w-2 shrink-0 rounded-full bg-primary animate-pulse" />;
  if (step.status === "failed") return <X className={`${cls} text-destructive`} />;
  if (step.kind === "tool") return <Database className={`${cls} text-muted-foreground`} />;
  if (step.step === "model_rewrite" || step.step === "model_fill_gap") {
    return <PenLine className={`${cls} text-amber-600`} />;
  }
  if (step.step === "report_complete") return <Check className={`${cls} text-primary/70`} />;
  return <Sparkles className={`${cls} text-primary/80`} />;
}

/** One row: what ran, from where, when, and how long it took. */
function StepRow({ step, t }) {
  const meta = [sourceText(step, t), clockTime(step.timestamp)].filter(Boolean).join(" · ");
  return (
    <li
      data-testid="assistant-trace-step"
      data-kind={step.kind}
      data-step={step.step}
      data-status={step.status}
      data-done={step.status === "done" ? "true" : "false"}
      className="flex items-center gap-2 rounded-md px-1 py-0.5 text-muted-foreground"
    >
      <StepIcon step={step} />
      <span className="min-w-0 flex-1 truncate">{stepText(step, t)}</span>
      {meta ? (
        <span
          data-testid="assistant-trace-step-meta"
          dir="ltr"
          className="shrink-0 truncate text-[11px] text-muted-foreground/70"
        >
          {meta}
        </span>
      ) : null}
      {step.status !== "done" ? (
        <span
          data-testid="assistant-trace-step-status"
          className={`shrink-0 text-[11px] ${step.status === "failed" ? "text-destructive" : "text-primary"}`}
        >
          {statusText(step, t)}
        </span>
      ) : null}
      <span className="num shrink-0 tabular-nums text-[11.5px] text-muted-foreground/80">
        {step.ms == null ? "…" : seconds(step.ms)} {t("salesAssistant.trace.sec")}
      </span>
    </li>
  );
}

export default function TracePanel({ trace, live = false }) {
  const t = useT();
  const steps = executionSteps(trace);
  const summary = traceSummary(trace);
  const [open, setOpen] = useState(live);

  useEffect(() => {
    if (live) setOpen(true);
  }, [live]);

  if (steps.length === 0 && !summary) return null;

  const measured = steps.filter((s) => Number.isFinite(s.ms)).reduce((sum, s) => sum + s.ms, 0);
  const total = summary && Number.isFinite(summary.total_ms) ? summary.total_ms : measured;
  const header = live
    ? t("salesAssistant.trace.workingNow")
    : t("salesAssistant.trace.stepsFor").replace("{s}", seconds(total || thinkingMs(trace)));

  return (
    <div data-testid="assistant-trace" className="mb-2 text-[12.5px]">
      <button
        type="button"
        data-testid="assistant-trace-toggle"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1.5 rounded-lg px-1.5 py-0.5 text-muted-foreground hover:bg-surface hover:text-foreground transition-colors"
      >
        <Clock className="h-3.5 w-3.5" />
        <span>{header}</span>
        <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div className="mt-1.5 border-s-2 border-border ps-3 space-y-1">
          <ul data-testid="assistant-trace-steps" className="space-y-0.5">
            {steps.map((s) => (
              <StepRow key={s.id} step={s} t={t} />
            ))}
          </ul>

          {summary && (
            <div data-testid="assistant-trace-summary" className="pt-1.5 space-y-1">
              <p className="num text-[11.5px] text-muted-foreground">
                {t("salesAssistant.trace.split")
                  .replace("{total}", seconds(summary.total_ms))
                  .replace("{model}", seconds(summary.model_ms))
                  .replace("{tools}", seconds(summary.tools_ms))
                  .replace("{other}", seconds(summary.other_ms))}
              </p>
              {Array.isArray(summary.reasons) && summary.reasons.length > 0 ? (
                <div data-testid="assistant-trace-why">
                  <p className="text-[11.5px] font-medium text-foreground/80">{t("salesAssistant.trace.why")}</p>
                  <ul className="mt-0.5 space-y-0.5">
                    {summary.reasons.map((r) => (
                      <li key={r} className="flex gap-1.5 text-[11.5px] text-muted-foreground">
                        <span aria-hidden="true">•</span>
                        <span>{r}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
                  <Check className="h-3 w-3 text-primary/70" />
                  {t("salesAssistant.trace.nothingSlow")}
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
