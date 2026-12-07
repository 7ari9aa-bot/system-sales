import { describe, expect, it } from "vitest";
import { resolveReturnTo } from "./authReturnTo";

describe("resolveReturnTo — the pure redirect validator", () => {
  it("passes a same-origin path through, keeping its query", () => {
    expect(resolveReturnTo("/inbox?tab=open")).toBe("/inbox?tab=open");
    expect(resolveReturnTo("/dashboard")).toBe("/dashboard");
  });
  it("defaults a missing value to the dashboard", () => {
    expect(resolveReturnTo(null)).toBe("/dashboard");
    expect(resolveReturnTo("")).toBe("/dashboard");
  });
  it("refuses open redirects: protocol-relative, backslash and cross-origin", () => {
    expect(resolveReturnTo("//evil.com/x")).toBe("/dashboard");
    expect(resolveReturnTo("/\\evil.com")).toBe("/dashboard");
    expect(resolveReturnTo("https://evil.com/x")).toBe("/dashboard");
  });
  it("strips the bootstrap params a returning URL must not carry", () => {
    expect(resolveReturnTo("/dashboard?access_token=abc")).toBe("/dashboard");
    expect(resolveReturnTo("/orders?app_id=1&tab=open")).toBe("/orders?tab=open");
  });
});
