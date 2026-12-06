import { describe, expect, it } from "vitest";
import {
  INACTIVITY_END_AFTER_MS,
  INACTIVITY_PROMPT_AFTER_MS,
  appendLiveLine,
  formatElapsed,
  inactivityDecision,
} from "./inactivity";

describe("inactivity safeguard", () => {
  it("stays quiet while audio keeps moving", () => {
    expect(inactivityDecision({ nowMs: 59_000, lastActivityMs: 30_000 })).toBe("ok");
  });

  it("prompts after 60s of silence in either direction", () => {
    expect(inactivityDecision({ nowMs: 60_000, lastActivityMs: 0 })).toBe("prompt");
    expect(inactivityDecision({ nowMs: 89_000, lastActivityMs: 0, promptedAtMs: 60_000 })).toBe("ok");
  });

  it("ends the call 30s after the prompt if nobody answers by speaking", () => {
    expect(
      inactivityDecision({ nowMs: 60_000 + INACTIVITY_END_AFTER_MS, lastActivityMs: 0, promptedAtMs: 60_000 }),
    ).toBe("end");
  });

  it("speaking after the prompt clears it instead of ending the call", () => {
    expect(
      inactivityDecision({ nowMs: 85_000, lastActivityMs: 80_000, promptedAtMs: 60_000 }),
    ).toBe("ok");
  });

  it("never prompts without a clock", () => {
    expect(inactivityDecision({ nowMs: NaN, lastActivityMs: 0 })).toBe("ok");
    expect(INACTIVITY_PROMPT_AFTER_MS).toBe(60_000);
    expect(INACTIVITY_END_AFTER_MS).toBe(30_000);
  });
});

describe("live transcript lines", () => {
  it("accumulates final lines and drops empty ones", () => {
    const lines = appendLiveLine([], { role: "user", text: "  كم المبيعات؟ " });
    expect(lines).toEqual([{ role: "user", text: "كم المبيعات؟" }]);
    expect(appendLiveLine(lines, { role: "assistant", text: "   " })).toBe(lines);
    expect(appendLiveLine(lines, null)).toBe(lines);
  });

  it("bounds a long call instead of growing without limit", () => {
    let lines = [];
    for (let i = 0; i < 120; i += 1) lines = appendLiveLine(lines, { role: "user", text: `line ${i}` });
    expect(lines).toHaveLength(100);
    expect(lines.at(-1).text).toBe("line 119");
  });

  it("formats the call timer as mm:ss", () => {
    expect(formatElapsed(0)).toBe("00:00");
    expect(formatElapsed(65)).toBe("01:05");
    expect(formatElapsed(600)).toBe("10:00");
  });
});
