import { describe, expect, it } from "vitest";

import { busyThread, clearOutgoingFor } from "./pendingTurn";

describe("busyThread", () => {
  it("الثريد اللي بيسأل هو اللي بيتقفل", () => {
    expect(busyThread({ activeId: "a", sending: true, pendingId: "a" })).toBe(true);
  });

  it("محادثة تانية مفتوحة ما بتتجمدش عشان سؤال في غيرها", () => {
    expect(busyThread({ activeId: "b", sending: true, pendingId: "a" })).toBe(false);
  });

  it("مفيش سؤال معلّق = مفيش تجميد", () => {
    expect(busyThread({ activeId: "a" })).toBe(false);
  });

  it("إنشاء ثريد أول مرة بيجمّد الشاشة الفاضية بس", () => {
    expect(busyThread({ activeId: null, creating: true })).toBe(true);
    expect(busyThread({ activeId: "a", creating: true })).toBe(false);
  });

  it("السؤال الأول بيتجمّد على الشاشة الفاضية لحد ما الثريد يتفتح", () => {
    expect(busyThread({ activeId: null, sending: true, pendingId: null })).toBe(true);
  });
});

describe("clearOutgoingFor", () => {
  it("بيشيل سطر الثريد اللي خلص", () => {
    expect(clearOutgoingFor({ threadId: "a", content: "كام بعت" }, "a")).toBeNull();
  });

  it("بيسيب سطر ثريد تاني معلّق", () => {
    const other = { threadId: "b", content: "كام رجع" };
    expect(clearOutgoingFor(other, "a")).toBe(other);
  });

  it("مفيش سطر = مفيش حاجة تتحرك", () => {
    expect(clearOutgoingFor(null, "a")).toBeNull();
  });
});
