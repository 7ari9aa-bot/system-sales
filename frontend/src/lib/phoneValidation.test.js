import { describe, expect, it } from "vitest";
import { validatePhone } from "./phoneValidation";

describe("validatePhone (signup shop phone)", () => {
  it("rejects the UX-pass junk number 123 with a clear Arabic error", () => {
    const r = validatePhone("123", "EG", "ar");
    expect(r.ok).toBe(false);
    expect(r.error).toContain("رقم هاتف صحيح");
    expect(r.error).toContain("01012345678");
  });

  it.each([
    ["01012345678", "EG", "+201012345678"],
    ["1012345678", "EG", "+201012345678"],
    ["+20 101 234 5678", "EG", "+201012345678"],
    ["00201012345678", "EG", "+201012345678"],
    ["٠١٠١٢٣٤٥٦٧٨", "EG", "+201012345678"],
    ["01112345678", "EG", "+201112345678"],
    ["01212345678", "EG", "+201212345678"],
    ["01512345678", "EG", "+201512345678"],
    ["0512345678", "SA", "+966512345678"],
    ["512345678", "SA", "+966512345678"],
    ["+966512345678", "SA", "+966512345678"],
    ["00966512345678", "SA", "+966512345678"],
    // A dial code names its own country, whatever the shop country is.
    ["+966512345678", "EG", "+966512345678"],
    ["+201012345678", "SA", "+201012345678"],
  ])("accepts %s (%s) as %s", (raw, country, e164) => {
    expect(validatePhone(raw, country, "ar")).toEqual({ ok: true, e164, error: null });
  });

  it.each([
    ["123", "EG"],
    ["0101234567", "EG"], // one digit short
    ["010123456789", "EG"], // one digit long
    ["01312345678", "EG"], // 013 is not an Egyptian mobile prefix
    ["0212345678", "EG"], // Cairo landline, not a mobile/WhatsApp
    ["+20123", "EG"],
    ["+966123456789", "SA"], // Saudi mobiles start with 5
    ["051234567", "SA"],
    ["123", "SA"],
    ["abcdefghij", "EG"],
    ["", "EG"],
    ["   ", "SA"],
  ])("rejects %s (%s)", (raw, country) => {
    const r = validatePhone(raw, country, "ar");
    expect(r.ok).toBe(false);
    expect(r.error).toBeTruthy();
  });

  it("gives the Saudi example for a Saudi shop", () => {
    expect(validatePhone("123", "SA", "ar").error).toContain("0512345678");
  });
});
