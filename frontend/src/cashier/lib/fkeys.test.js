import { describe, expect, it } from "vitest";
import { isPlainFunctionKey } from "./fkeys";

describe("isPlainFunctionKey", () => {
  it("accepts the plain F2/F4 keys", () => {
    expect(isPlainFunctionKey({ key: "F2" }, "F2")).toBe(true);
    expect(isPlainFunctionKey({ key: "F4" }, "F4")).toBe(true);
  });

  it("rejects modified chords so Ctrl+F2 / Alt+F4 never act on the till", () => {
    for (const mod of ["ctrlKey", "altKey", "metaKey", "shiftKey"]) {
      expect(isPlainFunctionKey({ key: "F2", [mod]: true }, "F2")).toBe(false);
      expect(isPlainFunctionKey({ key: "F4", [mod]: true }, "F4")).toBe(false);
    }
  });

  it("rejects other keys", () => {
    expect(isPlainFunctionKey({ key: "F1" }, "F2")).toBe(false);
    expect(isPlainFunctionKey({ key: "F3" }, "F4")).toBe(false);
  });
});
