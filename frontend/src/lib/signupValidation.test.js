import { describe, expect, it } from "vitest";
import { validateIdentityStep, validateShopDataStep } from "./signupValidation";

describe("validateIdentityStep (signup step 1)", () => {
  it("reports every empty required field in Arabic, inline per field", () => {
    const errors = validateIdentityStep({ email: "", password: "", confirmPassword: "" }, "ar");
    expect(errors.email).toContain("البريد الإلكتروني");
    expect(errors.password).toContain("كلمة المرور");
    expect(errors.confirmPassword).toContain("تأكيد كلمة المرور");
  });

  it("rejects a malformed email and a short password", () => {
    const errors = validateIdentityStep(
      { email: "not-an-email", password: "short", confirmPassword: "short" },
      "ar",
    );
    expect(errors.email).toBeTruthy();
    expect(errors.password).toContain("12");
    expect(errors.confirmPassword).toBeUndefined();
  });

  it("rejects mismatched passwords on the confirm field", () => {
    const errors = validateIdentityStep(
      { email: "a@b.test", password: "long-enough-password", confirmPassword: "different-password" },
      "ar",
    );
    expect(errors).toEqual({ confirmPassword: expect.stringContaining("غير متطابقتين") });
  });

  it("accepts a valid identity (full name is optional and not validated)", () => {
    expect(
      validateIdentityStep(
        { email: "a@b.test", password: "long-enough-password", confirmPassword: "long-enough-password" },
        "ar",
      ),
    ).toEqual({});
  });
});

describe("validateShopDataStep (signup step 3)", () => {
  it("requires shop name and a real mobile, per field", () => {
    const errors = validateShopDataStep({ shopName: " ", phone: "123", country: "EG" }, "ar");
    expect(errors.shopName).toContain("اسم المحل");
    expect(errors.phone).toContain("رقم هاتف صحيح");
  });

  it("accepts a valid shop (city is optional and not validated)", () => {
    expect(
      validateShopDataStep({ shopName: "محل", phone: "01012345678", country: "EG" }, "ar"),
    ).toEqual({});
  });
});
