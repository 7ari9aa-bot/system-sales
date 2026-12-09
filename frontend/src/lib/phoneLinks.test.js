import { describe, expect, it } from "vitest";
import { telHref, whatsappDigits, whatsappHref } from "./phoneLinks";

describe("whatsappHref (B-30)", () => {
  it("keeps canonical international numbers", () => {
    expect(whatsappHref("+20 101 234 5678")).toBe("https://wa.me/201012345678");
    expect(whatsappHref("00201012345678")).toBe("https://wa.me/201012345678");
    expect(whatsappHref("+966512345678")).toBe("https://wa.me/966512345678");
  });
  it("completes unambiguous local spellings", () => {
    expect(whatsappHref("01012345678")).toBe("https://wa.me/201012345678");
    expect(whatsappHref("0512345678")).toBe("https://wa.me/966512345678");
  });
  it("refuses to invent a country for ambiguous numbers", () => {
    expect(whatsappDigits("0123456")).toBeNull();
    expect(whatsappDigits("")).toBeNull();
    expect(whatsappDigits(null)).toBeNull();
    expect(whatsappHref("not a phone")).toBeNull();
  });
  it("builds tel links only for dialable numbers", () => {
    expect(telHref("+201012345678")).toBe("tel:+201012345678");
    expect(telHref("123")).toBeNull();
  });
});
