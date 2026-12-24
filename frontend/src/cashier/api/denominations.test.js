import { describe, expect, it } from "vitest";
import {
  denominationRows,
  denominationTotalMinor,
  denominationWire,
  hasDenominationCount,
} from "./denominations";

describe("denomination counting", () => {
  it("derives the total from pieces per face", () => {
    expect(denominationTotalMinor({ "200": "2", "0.50": "3", "1": "4" })).toBe(40550);
    expect(denominationTotalMinor({})).toBe(0);
  });
  it("refuses unreadable rows instead of guessing", () => {
    expect(denominationTotalMinor({ "200": "1.5" })).toBeNull();
    expect(denominationTotalMinor({ "200": "-1" })).toBeNull();
  });
  it("wire shape drops empty rows and keeps an explicit zero count", () => {
    expect(denominationWire({ "200": "1", "100": "" })).toEqual({ "200": 1 });
    expect(denominationWire({ "200": "0" })).toEqual({ "1": 0 });
    expect(denominationWire({})).toBeUndefined();
    expect(hasDenominationCount({ "5": "0" })).toBe(true);
  });
  it("stored rows render largest first without zeros", () => {
    expect(denominationRows({ "1": 3, "200": 1, "50": 0 })).toEqual([
      { face: "200", pieces: 1, totalMinor: 20000 },
      { face: "1", pieces: 3, totalMinor: 300 },
    ]);
  });
});
