import { describe, expect, it } from "vitest";
import {
  blankWeek,
  branchHoursPayload,
  formatHoursText,
  parseHoursText,
  validateWeek,
  weekFromBranchHours,
} from "./workingHours";

describe("validateWeek (silent-loss guard)", () => {
  it("names the day opened without times instead of dropping it", () => {
    const week = blankWeek();
    week.sat = { closed: false, open: "", close: "" };
    expect(validateWeek(week)).toEqual([
      "يوم السبت مفتوح من غير مواعيد — اكتب وقت الفتح ووقت الإغلاق أو علّمه «مغلق».",
    ]);
  });
  it("accepts overnight close (close < open), rejects equal times naming the day", () => {
    const week = blankWeek();
    week.mon = { closed: false, open: "12:00", close: "02:00" };
    expect(validateWeek(week)).toEqual([]);
    week.mon = { closed: false, open: "09:00", close: "09:00" };
    expect(validateWeek(week)[0]).toContain("الاثنين");
  });
  it("accepts a valid week and an all-closed week", () => {
    const week = blankWeek();
    week.sat = { closed: false, open: "09:00", close: "22:00" };
    expect(validateWeek(week)).toEqual([]);
    expect(validateWeek(blankWeek())).toEqual([]);
  });
});

describe("parseHoursText (legacy migration)", () => {
  it("parses the dialect range owners actually typed, all days", () => {
    const { week, parsed } = parseHoursText("من 9 الصبح لحد 10 بالليل");
    expect(parsed).toBe(true);
    expect(week.sat).toEqual({ closed: false, open: "09:00", close: "22:00" });
    expect(week.fri).toEqual({ closed: false, open: "09:00", close: "22:00" });
  });
  it("parses per-day lines and a closed Friday", () => {
    const { week, parsed } = parseHoursText(
      "السبت: من 10 صباحاً إلى 11 مساءً\nالجمعة: مغلق",
    );
    expect(parsed).toBe(true);
    expect(week.sat).toEqual({ closed: false, open: "10:00", close: "23:00" });
    expect(week.fri.closed).toBe(true);
  });
  it("round-trips its own formatted text", () => {
    const week = blankWeek();
    week.sat = { closed: false, open: "09:30", close: "22:00" };
    const again = parseHoursText(formatHoursText(week));
    expect(again.parsed).toBe(true);
    expect(again.week.sat).toEqual(week.sat);
    expect(again.week.fri.closed).toBe(true);
  });
  it("refuses to guess unparseable text", () => {
    expect(parseHoursText("بنفتح بدري ونقفل متأخر حسب الزحمة").parsed).toBe(false);
  });
  it("empty text is an honest blank week", () => {
    expect(parseHoursText("").parsed).toBe(true);
  });
});

describe("branch inherit vs own", () => {
  it("null/{} hours mean inherit, never an all-closed week", () => {
    expect(weekFromBranchHours(null)).toBeNull();
    expect(weekFromBranchHours({})).toBeNull();
  });
  it("own-hours payload states every day, so all-closed stays own", () => {
    const payload = branchHoursPayload(blankWeek());
    expect(Object.keys(payload)).toHaveLength(7);
    expect(payload.sat).toEqual({ closed: true });
    expect(weekFromBranchHours(payload)).not.toBeNull();
  });
});
