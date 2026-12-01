import { describe, expect, it } from "vitest";
import { callButtonAction, PRESS } from "./callButtonPress";

describe("callButtonAction", () => {
  it("opens the screen when no call is running", () => {
    expect(callButtonAction({ calling: false, micPrompt: false })).toBe(PRESS.OPEN);
  });

  it("closes the screen on the second press of a running call", () => {
    expect(callButtonAction({ calling: true, micPrompt: false })).toBe(PRESS.CLOSE);
  });

  it("resumes the mic instead of closing while the prompt is waiting", () => {
    // الشاشة هي اللي فيها «اضغط لتشغيل الميكروفون»: قفلها كان بيخفي الإرشاد قبل ما يتشاف.
    expect(callButtonAction({ calling: true, micPrompt: true })).toBe(PRESS.RESUME_MIC);
  });

  it("never asks for the mic when nothing is running", () => {
    expect(callButtonAction({ calling: false, micPrompt: true })).toBe(PRESS.OPEN);
  });
});
