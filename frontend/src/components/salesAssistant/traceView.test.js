import { describe, expect, it } from "vitest";
import {
  clockTime,
  executionSteps,
  seconds,
  sourceText,
  statusText,
  stepText,
  thinkingMs,
  traceSteps,
  traceSummary,
} from "./traceView";

const dict = {
  "salesAssistant.trace.step.sales": "بقرا المبيعات",
  "salesAssistant.trace.step.model_answer": "كتب الرد",
  "salesAssistant.trace.step.model_rewrite": "إعادة كتابة الرد",
  "salesAssistant.trace.step.model_fill_gap": "تكملة الرد",
  "salesAssistant.trace.step.reading_data": "قراءة بيانات",
  "salesAssistant.trace.source.inventory": "المخزون",
  "salesAssistant.trace.status.done": "تم",
  "salesAssistant.trace.status.running": "شغال",
  "salesAssistant.trace.status.failed": "فشل",
};
const t = (k, vars) => {
  const s = dict[k];
  if (s == null) return vars && typeof vars === "object" && "_fallback" in vars ? vars._fallback : k;
  return s;
};

const model = (id, ms, extra = {}) => [
  { id, kind: "model", phase: "start", at_ms: 0, purpose: extra.purpose ?? "answer" },
  ...(ms == null
    ? []
    : [{ id, kind: "model", phase: "end", at_ms: ms, ms, ok: true, tokens_out: 50, ...extra }]),
];
const tool = (id, ms, step = null) => [
  { id, kind: "tool", phase: "start", at_ms: 0, tool: "si_metric", step },
  { id, kind: "tool", phase: "end", at_ms: ms, ms, ok: true },
];

/** A trace as the server now serialises it: a safe execution step, never the thinking. */
const served = (id, step, status, atMs, extra = {}) => ({
  id,
  kind: "tool",
  phase: status === "running" ? "start" : "end",
  at_ms: atMs,
  step,
  label: step,
  source: "inventory",
  timestamp: "2026-12-02T14:02:07Z",
  status,
  ...(status === "done" ? { ms: atMs } : {}),
  ...extra,
});

describe("traceSteps", () => {
  it("joins start and end by id, in order, and keeps an open step open", () => {
    const s = traceSteps([...model(1, 4000), ...tool(2, 300, "بقرا المبيعات"), ...model(3, null)]);
    expect(s.map((x) => [x.id, x.kind, x.done])).toEqual([
      [1, "model", true],
      [2, "tool", true],
      [3, "model", false],
    ]);
    expect(s[1].step).toBe("بقرا المبيعات");
    expect(s[2].ms).toBeUndefined();
  });
  it("ignores the summary, junk and unknown kinds", () => {
    const s = traceSteps([
      null,
      5,
      { id: 0, kind: "summary", total_ms: 9 },
      { id: 4, kind: "x", phase: "start" },
      ...model(1, 10),
    ]);
    expect(s.map((x) => x.id)).toEqual([1]);
    expect(traceSteps(undefined)).toEqual([]);
  });
  it("a failed round is marked", () => {
    const [r] = traceSteps(model(1, 10, { ok: false }));
    expect(r.ok).toBe(false);
  });
  it("never carries a reasoning field, even when the payload still has one", () => {
    const [r] = traceSteps([...model(1, 10, { reasoning: "raw thinking", reasoning_content: "raw" })]);
    expect(r.reasoning).toBeUndefined();
    expect(Object.keys(r)).not.toContain("reasoning");
  });
});

describe("timings", () => {
  it("thinking time is the summary's when there is one, else the finished rounds", () => {
    const running = [...model(1, 4000), ...tool(2, 300), ...model(3, null)];
    expect(thinkingMs(running)).toBe(4000);
    expect(thinkingMs([...running, { id: 0, kind: "summary", total_ms: 9000, model_ms: 7777 }])).toBe(7777);
    expect(traceSummary(running)).toBeNull();
  });
  it("seconds read with one decimal and never negative", () => {
    expect(seconds(6420)).toBe("6.4");
    expect(seconds(-1)).toBe("0.0");
    expect(seconds(undefined)).toBe("0.0");
  });
});

describe("executionSteps", () => {
  it("gives one row per step with its code, source, timestamp and status", () => {
    const rows = executionSteps([served(1, "stock", "done", 120), served(2, "sales", "done", 400)]);
    expect(rows.map((r) => r.step)).toEqual(["stock", "sales"]);
    expect(rows[0].source).toBe("inventory");
    expect(rows[0].timestamp).toBe("2026-12-02T14:02:07Z");
    expect(rows[0].status).toBe("done");
    expect(rows[0].ms).toBe(120);
  });
  it("keeps the start and the end of one step as a single row", () => {
    const rows = executionSteps([served(1, "stock", "running", 10), served(1, "stock", "done", 90)]);
    expect(rows).toHaveLength(1);
    expect(rows[0].status).toBe("done");
    expect(rows[0].ms).toBe(90);
  });
  it("shows a step the server never ended as running", () => {
    const [r] = executionSteps([{ id: 1, kind: "tool", phase: "start", step: "stock", label: "stock" }]);
    expect(r.status).toBe("running");
    expect(r.ms).toBeNull();
  });
  it("names the summary as the closing step", () => {
    const rows = executionSteps([served(1, "stock", "done", 10), { id: 0, kind: "summary", total_ms: 900 }]);
    expect(rows.map((r) => r.step)).toEqual(["stock", "report_complete"]);
  });
  it("falls back to the generic read for a row written before the step codes", () => {
    const rows = executionSteps(tool(1, 5, "بقرا المبيعات"));
    expect(rows[0].step).toBe("reading_data");
    expect(rows[0].label).toBe("بقرا المبيعات");
  });
  it("drops reasoning text that a payload still carries", () => {
    const [r] = executionSteps([
      served(1, "stock", "done", 10, { reasoning: "raw thinking", reasoning_content: "raw", nested: { reasoning: "x" } }),
    ]);
    expect(JSON.stringify(r)).not.toContain("raw thinking");
    expect(JSON.stringify(r)).not.toContain("reasoning");
  });
});

describe("labels", () => {
  it("translates a step code the build knows", () => {
    expect(stepText({ step: "sales", label: "reading the period's sales" }, t)).toBe("بقرا المبيعات");
  });
  it("uses the server's English label for a code it does not know", () => {
    expect(stepText({ step: "brand_new", label: "did something new" }, t)).toBe("did something new");
  });
  it("names a rewrite and a fill as such", () => {
    expect(stepText({ step: "model_rewrite", label: "rewrote" }, t)).toBe("إعادة كتابة الرد");
    expect(stepText({ step: "model_fill_gap", label: "filled" }, t)).toBe("تكملة الرد");
  });
  it("translates the source and the status", () => {
    expect(sourceText({ source: "inventory" }, t)).toBe("المخزون");
    expect(statusText({ status: "failed" }, t)).toBe("فشل");
  });
  it("reads the clock time in Latin digits and never throws on junk", () => {
    expect(clockTime("2026-12-02T14:02:07Z")).toMatch(/^\d{2}:\d{2}:\d{2}$/);
    expect(clockTime("not a date")).toBe("");
    expect(clockTime(null)).toBe("");
  });
});
