/** How to present an answer's measured timeline: which steps actually ran, from which source,
 *  when, and how each ended, plus why the whole answer took what it took.
 *
 *  The server appends events while the answer is written (backend chat/trace.py) and serialises
 *  them through backend chat/trace_view.py, which DROPS the model's own thinking and attaches the
 *  safe execution step to every event. So nothing here reads a reasoning field: the panel shows
 *  what ran, never what the model was thinking while it ran.
 *  Plain functions so the rules are testable without a browser.
 */

const STATUSES = new Set(["done", "running", "failed"]);

/** One row per step, oldest first, with its end merged in. The summary is not a step. */
export function traceSteps(trace) {
  const byId = new Map();
  for (const ev of Array.isArray(trace) ? trace : []) {
    if (!ev || typeof ev !== "object" || ev.kind === "summary") continue;
    if (typeof ev.id !== "number" || ev.id < 1) continue;
    if (ev.kind !== "model" && ev.kind !== "tool") continue;
    const row = byId.get(ev.id) ?? { id: ev.id, kind: ev.kind, done: false };
    if (ev.phase === "start") {
      row.startedAtMs = ev.at_ms ?? 0;
      if (ev.kind === "model") row.purpose = ev.purpose || "answer";
      if (ev.kind === "tool") {
        row.tool = ev.tool ?? null;
        row.step = typeof ev.step === "string" && ev.step.trim() ? ev.step.trim() : null;
      }
    } else if (ev.phase === "end") {
      row.done = true;
      row.ms = Number.isFinite(ev.ms) ? ev.ms : null;
      row.ok = ev.ok !== false;
      if (ev.kind === "model") {
        row.tokensOut = Number.isFinite(ev.tokens_out) ? ev.tokens_out : null;
        row.answered = ev.answered === true;
      }
    }
    byId.set(ev.id, row);
  }
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** The summary the server wrote when the answer finished, or null while it is still running. */
export function traceSummary(trace) {
  const list = Array.isArray(trace) ? trace : [];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const ev = list[i];
    if (ev && ev.kind === "summary" && Number.isFinite(ev.total_ms)) return ev;
  }
  return null;
}

/** Measured thinking time: the sum of the finished rounds. */
export function thinkingMs(trace) {
  const summary = traceSummary(trace);
  if (summary && Number.isFinite(summary.model_ms)) return summary.model_ms;
  return traceSteps(trace)
    .filter((s) => s.kind === "model" && s.done && Number.isFinite(s.ms))
    .reduce((sum, s) => sum + s.ms, 0);
}

/** Seconds with one decimal, the way the owner reads them ("6.4"). */
export function seconds(ms) {
  if (!Number.isFinite(ms) || ms < 0) return "0.0";
  return (ms / 1000).toFixed(1);
}

/** The step code of an event, from the server's own code when it sent one.
 *
 *  A row written before the codes existed carries only the tool's Arabic step line; it is shown
 *  as the read it was, under the generic "read shop data" wording, rather than dropped.
 */
function stepCode(ev) {
  if (typeof ev.step === "string" && /^[a-z][a-z0-9_]*$/.test(ev.step.trim())) return ev.step.trim();
  if (ev.kind === "summary") return "report_complete";
  if (ev.kind === "tool") return "reading_data";
  if (ev.purpose === "rewrite") return "model_rewrite";
  if (ev.purpose === "fill_gap") return "model_fill_gap";
  return "model_answer";
}

const SOURCE_BY_STEP = {
  sales: "sales", stock: "inventory", finance: "finance", purchasing: "purchasing",
  cashier: "cashier", orders: "orders", customers: "customers", activity: "customers",
  why: "analysis", status: "data", settings: "settings", returns: "returns", drawer: "cashier",
  reading_data: "data", model_answer: "model", model_rewrite: "model", model_fill_gap: "model",
  report_complete: "assistant",
};

/** The execution steps the panel renders: what ran, from where, when, and how it ended.
 *
 *  The server sends one event per phase of a step (a `start` and an `end`) carrying the SAME step
 *  code, source, timestamp and status; the later event is the one that knows the measured time, so
 *  the last event of each id is the row. A step the server never ended stays `running`.
 */
export function executionSteps(trace) {
  const byId = new Map();
  let seen = 0;
  for (const ev of Array.isArray(trace) ? trace : []) {
    if (!ev || typeof ev !== "object") continue;
    if (ev.kind !== "model" && ev.kind !== "tool" && ev.kind !== "summary") continue;
    if (ev.kind === "summary" && !Number.isFinite(ev.total_ms)) continue;
    const key = ev.id ?? `anon-${seen}`;
    seen += 1;
    const code = stepCode(ev);
    const previous = byId.get(key);
    const status = STATUSES.has(ev.status)
      ? ev.status
      : (previous?.status ?? (ev.phase === "start" ? "running" : "done"));
    const legacyLabel =
      typeof ev.step === "string" && !/^[a-z][a-z0-9_]*$/.test(ev.step.trim()) ? ev.step.trim() : "";
    byId.set(key, {
      id: key,
      kind: ev.kind,
      step: code,
      label: typeof ev.label === "string" && ev.label.trim() ? ev.label.trim() : (previous?.label || legacyLabel),
      source: typeof ev.source === "string" && ev.source.trim() ? ev.source.trim() : (SOURCE_BY_STEP[code] ?? "data"),
      timestamp: typeof ev.timestamp === "string" && ev.timestamp.trim() ? ev.timestamp : (previous?.timestamp ?? null),
      status,
      ms: Number.isFinite(ev.ms) ? ev.ms : (previous?.ms ?? null),
      atMs: Number.isFinite(ev.at_ms) ? ev.at_ms : (previous?.atMs ?? null),
    });
  }
  return [...byId.values()];
}

/** What a step is called, in the reader's language. The server sends a stable code plus an
 *  English label; the label is only the fallback for a code this build does not know yet. */
export function stepText(step, t) {
  if (!step) return "";
  return t(`salesAssistant.trace.step.${step.step}`, { _fallback: step.label || step.step });
}

/** Where the step read from ("sales", "inventory", "model", …), in the reader's language. */
export function sourceText(step, t) {
  if (!step) return "";
  return t(`salesAssistant.trace.source.${step.source}`, { _fallback: step.source });
}

/** How the step ended ("done", "running", "failed"), in the reader's language. */
export function statusText(step, t) {
  if (!step) return "";
  return t(`salesAssistant.trace.status.${step.status}`, { _fallback: step.status });
}

/** The clock time a step ran at, "14:02:07", from the server's ISO timestamp. Latin digits and
 *  LTR always, because a timestamp read right-to-left is unreadable. Empty when unparseable. */
export function clockTime(timestamp) {
  if (typeof timestamp !== "string" || !timestamp) return "";
  const at = new Date(timestamp);
  if (Number.isNaN(at.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(at.getHours())}:${pad(at.getMinutes())}:${pad(at.getSeconds())}`;
}
