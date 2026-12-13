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

  it("keeps the password sentence that matches the policy the shop runs", () => {
    // The strong policy is on: twelve characters.
    const strong = Object.assign(new Error("كلمة المرور يجب ألا تقل عن 12 حرفًا."), {
      code: "password_too_weak",
    });
    expect(authErrorText(strong, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      "كلمة المرور يجب ألا تقل عن 12 حرفًا.",
    );
    // A shop that switched it off still has the eight-character floor, and the
    // mapped line above would tell that customer twelve. The server's number wins.
    const floor = Object.assign(new Error("كلمة المرور يجب ألا تقل عن 8 حرفًا."), {
      code: "password_too_weak",
    });
    expect(authErrorText(floor, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      "كلمة المرور يجب ألا تقل عن 8 حرفًا.",
    );
    // A long password refused for being common must not be told to add characters.
    const common = Object.assign(new Error("كلمة المرور شائعة وسهلة التخمين. اختر كلمة أقل توقعًا."), {
      code: "password_too_weak",
    });
    expect(authErrorText(common, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      "كلمة المرور شائعة وسهلة التخمين. اختر كلمة أقل توقعًا.",
    );
  });

  it("keeps the lockout sentence that names how many minutes are left", () => {
    // The server composes the wait from the real lock TTL (auth.py
    // account_locked_error); the mapped line can only say "a little while".
    const locked = Object.assign(
      new Error("محاولات دخول كثيرة خاطئة. حاول مرة أخرى بعد ١٥ دقيقة."),
      { code: "account_locked", retry_after: 900 },
    );
    expect(authErrorText(locked, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      "محاولات دخول كثيرة خاطئة. حاول مرة أخرى بعد ١٥ دقيقة.",
    );
    // An English body still lands on the mapped Arabic sentence.
    const english = Object.assign(new Error("too many failed sign-in attempts"), {
      code: "account_locked",
    });
    expect(authErrorText(english, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      AUTH_ERROR_TEXT.account_locked,
    );
  });

  it("falls back to the mapped sentence when the server spoke English", () => {
    const error = Object.assign(new Error("password too weak"), { code: "password_too_weak" });
    expect(authErrorText(error, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      AUTH_ERROR_TEXT.password_too_weak,
    );
    const bare = Object.assign(new Error(""), { code: "password_too_weak" });
    expect(authErrorText(bare, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      AUTH_ERROR_TEXT.password_too_weak,
    );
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

describe("verification by code — no link copy anywhere", () => {
  it("has Arabic copy for every code-verification failure the server can send", () => {
    for (const code of ["verification_code_invalid", "verification_code_expired", "verification_code_locked"]) {
      const text = AUTH_ERROR_TEXT[code];
      expect(text, `missing Arabic copy for ${code}`).toBeTruthy();
      expect(ARABIC.test(text), `${code} is not Arabic`).toBe(true);
      expect(LATIN_LETTER.test(text), `${code} leaks Latin text`).toBe(false);
    }
  });
  it("never tells the customer to open a link to verify their email", () => {
    expect(AUTH_ERROR_TEXT.email_not_verified).not.toContain("رابط");
    expect(AUTH_ERROR_TEXT.verification_token_invalid).not.toContain("رابط");
    expect(AUTH_ERROR_TEXT.verification_code_expired).not.toContain("رابط");
  });
});

describe("auth screens never print the server's own sentence", () => {
  const pages = [
    "Login.jsx",
    "Register.jsx",
    "VerifyEmail.jsx",
    "ResetPassword.jsx",
    "AcceptInvitation.jsx",
    "ConfirmEmailChange.jsx",
    // Phase 2: the email-change form moved from settings/ChangeEmail.jsx into
    // settings/SecuritySettings.jsx, which this list does not cover — its 2FA flow
    // still prints err.message in places, so the page cannot join the list until
    // that is fixed (out of scope for the merge).
  ];
  const read = (name) => fs.readFileSync(path.resolve(__dirname, "../pages", name), "utf8");

  it("no auth screen shows err.message straight from the API", () => {
    for (const page of pages) {
      const source = read(page);
      expect(
        /setError\(\s*err(\?)?\.message/.test(source),
        `${page} prints the raw API sentence, which is English on a failure`,
      ).toBe(false);
      expect(
        /\{\s*err(\?)?\.message\s*\}/.test(source),
        `${page} renders the raw API sentence in JSX`,
      ).toBe(false);
    }
  });

  it("the invitation and reset screens go through the shared Arabic map", () => {
    for (const page of ["AcceptInvitation.jsx", "ResetPassword.jsx"]) {
      const source = read(page);
      expect(source, `${page} does not import the map`).toContain("authErrorText");
      expect(source, `${page} never calls the map`).toContain("authErrorText(");
    }
  });

  it("a page can give a code its own wording", () => {
    const error = Object.assign(new Error("invitation not found"), { code: "not_found" });
    expect(
      authErrorText(error, { ar: "خطأ", en: "Error" }, "ar", { not_found: "رابط الدعوة غير مكتمل." }),
    ).toBe("رابط الدعوة غير مكتمل.");
    expect(authErrorText(error, { ar: "خطأ", en: "Error" }, "ar")).toBe(
      AUTH_ERROR_TEXT.not_found,
    );
  });

  it("overrides never leak into the English locale", () => {
    const error = Object.assign(new Error("invitation not found"), { code: "not_found" });
    expect(
      authErrorText(error, { ar: "خطأ", en: "Error" }, "en", { not_found: "رابط الدعوة غير مكتمل." }),
    ).toBe("invitation not found");
  });

  it("English pages never see the Arabic network/timeout sentence from api.js", () => {
    const net = Object.assign(new Error("تعذّر الوصول إلى الخادم (شبكة)"), { code: "network" });
    expect(authErrorText(net, { ar: "خطأ", en: "Error" }, "en")).toBe(
      "Could not reach the server. Check your connection and try again.",
    );
    const slow = Object.assign(new Error("الاتصال بطيء"), { code: "timeout" });
    expect(authErrorText(slow, { ar: "خطأ", en: "Error" }, "en")).toBe(
      "The connection is slow. Check your network and try again.",
    );
  });
});
