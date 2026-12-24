import { describe, expect, it } from "vitest";
import { custodyRange } from "./useCashierCustody";

describe("custodyRange", () => {
  it("turns the page period into the endpoint's half-open [start, end)", () => {
    // Cairo morning of 2026-12-23: today is [23rd, 24th), 7d ends tomorrow too.
    const now = new Date("2026-12-23T08:00:00Z");
    // December in Cairo is +02:00; bounds are Cairo midnights, not UTC.
    expect(custodyRange("today", now)).toEqual({
      start: "2026-12-23T00:00:00+02:00",
      end: "2026-12-24T00:00:00+02:00",
    });
    expect(custodyRange("7d", now)).toEqual({
      start: "2026-12-17T00:00:00+02:00",
      end: "2026-12-24T00:00:00+02:00",
    });
    expect(custodyRange("30d", now).start).toBe("2026-11-24T00:00:00+02:00");
  });
});
