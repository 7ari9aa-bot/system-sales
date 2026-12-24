import { describe, expect, it } from "vitest";
import {
  abbrevMoney,
  addMoney,
  exactMoney,
  formatDay,
  formatTime,
  hourInZone,
  hourLabel,
  isDelayed,
} from "./format";

describe("homepage money formatting", () => {
  it("abbreviates large amounts and keeps the exact figure exact", () => {
    expect(abbrevMoney("1284951.00", "ar", "EGP")).toEqual({ value: "1.28", unit: "مليون \u202Dج.م\u202C" });
    expect(abbrevMoney("128500.00", "ar", "EGP")).toEqual({ value: "128.5", unit: "ألف \u202Dج.م\u202C" });
    expect(abbrevMoney("412800.00", "en", "EGP")).toEqual({ value: "412.8", unit: "K EGP" });
    expect(abbrevMoney("697.00", "ar", "EGP")).toEqual({ value: "697", unit: "\u202Dج.م\u202C" });
    expect(exactMoney("1284951.00", "ar", "EGP")).toBe("\u20661,284,951\u00A0\u202Dج.م\u202C\u2069");
    expect(exactMoney("1284951.50", "en", "EGP")).toBe("\u2066EGP\u00A01,284,951.50\u2069");
    expect(exactMoney("-1250.00", "ar", "EGP")).toBe("\u2066-1,250\u00A0\u202Dج.م\u202C\u2069");
  });

  it("rounds sub-cent amounts (assistant cost) to cents", () => {
    expect(exactMoney("0.850784", "ar", "USD")).toBe("\u20670.85\u00A0دولار\u2069");
    expect(abbrevMoney("0.850784", "ar", "USD")).toEqual({ value: "0.85", unit: "دولار" });
    expect(exactMoney("0.855", "en", "USD")).toBe("\u2066USD\u00A00.86\u2069");
    expect(exactMoney("-0.004", "en", "USD")).toBe("\u2066USD\u00A00\u2069");
  });

  it("sums decimal strings in integer cents without float drift", () => {
    expect(addMoney(["5000.00", "176200.10", "-52800.20"])).toBe("128399.90");
    expect(addMoney(["0.10", "0.20"])).toBe("0.30");
    expect(addMoney([])).toBe("0.00");
  });
});

describe("homepage dates in the shop timezone", () => {
  it("reads the hour and clock in Africa/Cairo, not UTC", () => {
    // 15:20 UTC is 17:20 in Cairo (UTC+2 in December).
    expect(hourInZone("2026-12-24T15:20:00Z", "Africa/Cairo")).toBe(17);
    expect(formatTime("2026-12-24T15:20:00Z", "Africa/Cairo")).toBe("17:20");
  });

  it("formats date-only values without a timezone day shift", () => {
    expect(formatDay("2026-12-25", "ar", "Africa/Cairo")).toContain("25");
    expect(formatDay("2026-12-25", "en", "Africa/Cairo")).toContain("25");
  });

  it("labels hours in both languages", () => {
    expect(hourLabel(16, "ar")).toBe("4 عصرًا");
    expect(hourLabel(16, "en")).toBe("4 PM");
    expect(hourLabel(0, "en")).toBe("12 AM");
  });

  it("flags incoming expected before the business day as delayed", () => {
    expect(isDelayed({ expected_at: "2026-12-23", status: "ordered" }, "2026-12-24")).toBe(true);
    expect(isDelayed({ expected_at: "2026-12-25", status: "ordered" }, "2026-12-24")).toBe(false);
    expect(isDelayed({ expected_at: "2026-12-23", status: "received" }, "2026-12-24")).toBe(false);
    expect(isDelayed({ expected_at: null, status: "ordered" }, "2026-12-24")).toBe(false);
  });
});
