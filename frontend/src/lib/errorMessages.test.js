import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { AUTH_ERROR_TEXT, authErrorText } from "./errorMessages";

const ARABIC = /[\u0600-\u06FF]/;
const LATIN_LETTER = /[A-Za-z]/;

/** The codes the identity layer pins, read from the backend source of truth. */
function backendIdentityCodes() {
  const file = path.resolve(__dirname, "../../../backend/app/modules/identity/errors.py");
  const source = fs.readFileSync(file, "utf8");
  return [...source.matchAll(/code = "([a-z_]+)"/g)].map((m) => m[1]);
}

describe("auth error copy", () => {
  it("has one Arabic sentence per identity code the backend pins", () => {
    const codes = backendIdentityCodes();
    expect(codes.length).toBeGreaterThan(5);
    for (const code of codes) {
      const text = AUTH_ERROR_TEXT[code];
      expect(text, `missing Arabic copy for ${code}`).toBeTruthy();
      expect(ARABIC.test(text), `${code} is not Arabic`).toBe(true);
      expect(LATIN_LETTER.test(text), `${code} leaks Latin text`).toBe(false);
    }
  });

  it("keeps every entry Arabic and free of Latin letters", () => {
    for (const [code, text] of Object.entries(AUTH_ERROR_TEXT)) {
      expect(ARABIC.test(text), code).toBe(true);
      expect(LATIN_LETTER.test(text), code).toBe(false);
    }
  });

  it("never shows the server's English message on an Arabic page", () => {
    const error = Object.assign(new Error("invalid credentials"), { code: "invalid_credentials" });
    expect(authErrorText(error, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      AUTH_ERROR_TEXT.invalid_credentials,
    );
    const unknown = Object.assign(new Error("some internal english detail"), { code: "weird_code" });
    expect(authErrorText(unknown, { ar: "تعذّر الآن", en: "Error" }, "ar")).toBe("تعذّر الآن");
  });

  it("keeps the precise English message on an English page", () => {
    const error = Object.assign(new Error("email or password is incorrect"), {
      code: "invalid_credentials",
    });
    expect(authErrorText(error, { ar: "خطأ", en: "Error" }, "en")).toBe(
      "email or password is incorrect",
    );
  });
});
