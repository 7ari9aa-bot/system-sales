import { describe, expect, it } from "vitest";
import { normalizeSettingsPayload } from "./AnalyticsAgentCard";

// Regression: a definitions payload that was not a list threw while the AI screen was
// rendering, and the whole page was replaced by the error boundary — the dialect card below
// it, which had loaded fine, became unreachable.
describe("an analytics-agent payload the server should never send cannot take the screen down", () => {
  it("an object where a list was promised renders an empty card, not an exception", () => {
    const { defs, values } = normalizeSettingsPayload({ detail: "boom" }, {});
    expect(defs).toEqual([]);
    expect(values).toEqual({});
  });

  it("missing or null payloads are treated as empty", () => {
    expect(normalizeSettingsPayload(undefined, null)).toEqual({ defs: [], values: {} });
  });

  it("a real payload is passed through unchanged", () => {
    const { defs, values } = normalizeSettingsPayload(
      [{ key: "analytics_agent.enabled" }],
      { "analytics_agent.enabled": { value: true } },
    );
    expect(defs).toHaveLength(1);
    expect(values).toEqual({ "analytics_agent.enabled": true });
  });

  it("an effective entry with no resolved value does not throw", () => {
    expect(normalizeSettingsPayload([], { k: null }).values).toEqual({ k: undefined });
  });
});

import { loadSettingsPayloads } from "./AnalyticsAgentCard";

// Regression: the card sat on «جارٍ التحميل…» until the owner reloaded the page, because
// Promise.all waits for the slower of two independent reads and a hung request never rejects.
// NN/G #1: feedback within a reasonable time; an endless spinner hides a dead read.
describe("a settings read that never settles becomes a visible error, not an endless spinner", () => {
  const never = () => new Promise(() => {});

  it("a hung request returns an error once the deadline passes instead of hanging for ever", async () => {
    const out = await loadSettingsPayloads(() => Promise.resolve([{ key: "a" }]), never, 10);
    expect(out.error).toBe("timeout");
  });

  it("a failed definitions read is reported, not swallowed", async () => {
    const out = await loadSettingsPayloads(
      () => Promise.reject(new Error("403")),
      () => Promise.resolve({}),
      50,
    );
    expect(out.error).toBe("403");
    expect(out.defs).toEqual([]);
  });

  it("a failed effective read still renders the card with default values", async () => {
    const out = await loadSettingsPayloads(
      () => Promise.resolve([{ key: "analytics_agent.enabled" }]),
      () => Promise.reject(new Error("500")),
      50,
    );
    expect(out.error).toBe("");
    expect(out.defs).toHaveLength(1);
    expect(out.values).toEqual({});
  });

  it("both reads answering fast loads values without waiting for the deadline", async () => {
    const started = Date.now();
    const out = await loadSettingsPayloads(
      () => Promise.resolve([{ key: "analytics_agent.enabled" }]),
      () => Promise.resolve({ "analytics_agent.enabled": { value: true } }),
      5000,
    );
    expect(Date.now() - started).toBeLessThan(1000);
    expect(out.values).toEqual({ "analytics_agent.enabled": true });
  });
});
