/** What the assistant did before answering, in plain words — no numbers.
 *
 *  Response speed is a developer concern, not a client setting: the panel used
 *  to show "Thought for N s", per-step seconds and a model/tools/other split.
 *  All of that is gone from the client chat. What stays is the deterministic
 *  why-summary the server writes from measured events ("read your sales",
 *  "rewrote the answer") — the reason the answer took what it took, without a
 *  stopwatch attached. The measured timings still exist server-side and in the
 *  developer TimingPanel under Agent Settings → Advanced.
 *
 *  The server strips the model's own thinking before serialisation (issue #143),
 *  so no step here ever opens to it. All logic is in traceView.js. */
import React, { useEffect, useState } from "react";
import { Brain, Check, ChevronDown, Clock, Database, PenLine, X } from "lucide-react";
import { useT } from "@/lib/i18n";
import { stepLabel, traceSteps, traceSummary } from "./traceView";

function StepIcon({ step }) {
  const cls = "h-3.5 w-3.5 shrink-0";
  if (!step.done) return <span className="mx-[3px] h-2 w-2 shrink-0 rounded-full bg-primary animate-pulse" />;
  if (step.ok === false) return <X className={`${cls} text-destructive`} />;
  if (step.kind === "tool") return <Database className={`${cls} text-muted-foreground`} />;
  if (step.purpose === "rewrite" || step.purpose === "fill_gap") return <PenLine className={`${cls} text-amber-600`} />;
  return <Brain className={`${cls} text-primary/80`} />;
}

export default function TracePanel({ trace, live = false }) {
  const t = useT();
  const steps = traceSteps(trace);
  const summary = traceSummary(trace);
  const [open, setOpen] = useState(live);

  useEffect(() => {
    if (live) setOpen(true);
  }, [live]);

  if (steps.length === 0 && !summary) return null;

  const header = live ? t("salesAssistant.trace.thinkingNow") : t("salesAssistant.trace.thought");

  return (
    <div data-testid="assistant-trace" className="mb-2 text-[12.5px]">
      <button
        type="button"
        data-testid="assistant-trace-toggle"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-[3px] rounded-lg px-1.5 py-0.5 text-muted-foreground hover:bg-surface hover:text-foreground transition-colors"
      >
        <Clock className="h-3.5 w-3.5" />
        <span>{header}</span>
        <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div className="mt-1.5 border-s-2 border-border ps-3 space-y-1">
          <ul data-testid="assistant-trace-steps" className="space-y-0.5">
            {steps.map((s) => (
              <li key={s.id} data-testid="assistant-trace-step" data-kind={s.kind} data-done={s.done ? "true" : "false"}>
                <div className={`flex w-full items-center gap-[3px] rounded-md px-1 py-0.5 text-start ${s.done ? "text-muted-foreground" : "text-foreground"}`}>
                  <StepIcon step={s} />
                  <span className="min-w-0 flex-1 truncate">{stepLabel(s, steps, t)}</span>
                </div>
              </li>
            ))}
          </ul>

          {summary && (
            <div data-testid="assistant-trace-summary" className="pt-1.5 space-y-1">
              {Array.isArray(summary.reasons) && summary.reasons.length > 0 ? (
                <div data-testid="assistant-trace-why">
                  <p className="text-[11.5px] font-medium text-foreground/80">{t("salesAssistant.trace.why")}</p>
                  <ul className="mt-0.5 space-y-0.5">
                    {summary.reasons.map((r) => (
                      <li key={r} className="flex gap-[3px] text-[11.5px] text-muted-foreground">
                        <span aria-hidden="true">•</span>
                        <span>{r}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="flex items-center gap-[3px] text-[11.5px] text-muted-foreground">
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
