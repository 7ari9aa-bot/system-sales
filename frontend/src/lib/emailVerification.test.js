// Failing-first tests for email verification by CODE (HAMED, 2026-12-07):
// the magic LINK is cancelled entirely — a short numeric code is sent to
// the email and typed into the app. Covers signup verification AND the
// change-email step.
//
// CONTRACT (frontend/backend, design §11): the backend worker owns the
// code endpoints; this module is the ONE place that names them, so a shape
// change lands here and nowhere else:
//   POST /auth/verify-email        {email, code}          (was: {token})
//   POST /auth/resend-verification  {email, captcha_token?}
//   POST /auth/email-change/confirm {code, email}        (was: {token})
//   POST /auth/email-change/resend  {email}
// Code length / cooldown follow the big-platform pattern: 6 digits (Google,
// GitHub, Stripe, WhatsApp), 60s resend cooldown, single-use, time-limited.
import { describe, expect, it, vi, beforeEach } from "vitest";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(),
  publicApi: vi.fn(),
}));

const lib = await import("./emailVerification");
const { api, publicApi } = await import("@/lib/api");

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the code itself", () => {
  it("is 6 digits — the big-platform pattern, not the 4 the design first guessed", () => {
    expect(lib.VERIFICATION_CODE_LENGTH).toBe(6);
  });
  it("accepts exactly 6 digits, nothing else", () => {
    expect(lib.isCompleteCode("123456")).toBe(true);
    for (const bad of ["12345", "1234567", "12345a", "", " 123456", "١٢٣٤٥٦"]) {
      expect(lib.isCompleteCode(bad)).toBe(false);
    }
  });
  it("sanitises typing to digits only, capped at 6", () => {
    expect(lib.sanitiseCode("12a34 56b7")).toBe("123456");
    // Arabic-Indic digits normalise instead of vanishing (deep-audit A22).
    expect(lib.sanitiseCode("١٢٣٤٥٦")).toBe("123456");
  });
});

describe("resend cooldown", () => {
  it("is 60 seconds", () => {
    expect(lib.RESEND_COOLDOWN_SECONDS).toBe(60);
  });
  it("counts down from the last send and never goes negative", () => {
    const sentAt = 1_000_000;
    expect(lib.cooldownRemainingSeconds(sentAt, sentAt)).toBe(60);
    expect(lib.cooldownRemainingSeconds(sentAt, sentAt + 15_000)).toBe(45);
    expect(lib.cooldownRemainingSeconds(sentAt, sentAt + 60_000)).toBe(0);
    expect(lib.cooldownRemainingSeconds(sentAt, sentAt + 120_000)).toBe(0);
    expect(lib.cooldownRemainingSeconds(null, sentAt)).toBe(0);
  });
});

describe("verifyEmailCode — correct code verifies", () => {
  it("posts the email + code, never a token", async () => {
    publicApi.mockResolvedValue({ ok: true });
    await lib.verifyEmailCode({ email: "owner@example.com", code: "123456" });
    expect(publicApi).toHaveBeenCalledWith("/auth/verify-email", {
      body: { email: "owner@example.com", code: "123456" },
    });
    expect(JSON.stringify(publicApi.mock.calls[0])).not.toContain("token");
  });
  it("refuses to send an incomplete code", async () => {
    await expect(lib.verifyEmailCode({ email: "a@b.c", code: "123" })).rejects.toThrow();
    expect(publicApi).not.toHaveBeenCalled();
  });
});

describe("resendVerificationCode", () => {
  it("posts the email, plus the captcha token when one was solved", async () => {
    publicApi.mockResolvedValue(null);
    await lib.resendVerificationCode({ email: "owner@example.com", captchaToken: "cap" });
    expect(publicApi).toHaveBeenCalledWith("/auth/resend-verification", {
      body: { email: "owner@example.com", captcha_token: "cap" },
    });
    await lib.resendVerificationCode({ email: "owner@example.com" });
    expect(publicApi).toHaveBeenCalledWith("/auth/resend-verification", {
      body: { email: "owner@example.com" },
    });
  });
});

describe("confirmEmailChangeCode — the change-email step is a code too", () => {
  it("posts the code and the new address, never a token", async () => {
    publicApi.mockResolvedValue({ status: "applied" });
    await lib.confirmEmailChangeCode({ code: "654321", email: "new@example.com" });
    expect(publicApi).toHaveBeenCalledWith("/auth/email-change/confirm", {
      body: { code: "654321", email: "new@example.com" },
    });
    expect(JSON.stringify(publicApi.mock.calls[0])).not.toContain("token");
  });
  it("refuses a code with no inbox named — the guess budget needs one", async () => {
    await expect(lib.confirmEmailChangeCode({ code: "654321" })).rejects.toThrow(/inbox/);
    expect(publicApi).not.toHaveBeenCalled();
  });
});

describe("resendEmailChangeCode", () => {
  it("asks for a fresh code for the new address", async () => {
    publicApi.mockResolvedValue(null);
    await lib.resendEmailChangeCode({ email: "new@example.com" });
    expect(publicApi).toHaveBeenCalledWith("/auth/email-change/resend", {
      body: { email: "new@example.com" },
    });
  });
});

describe("classifyVerificationError — wrong / expired / locked in plain Arabic terms", () => {
  it("maps a wrong code", () => {
    expect(lib.classifyVerificationError({ code: "verification_code_invalid" })).toBe("wrong");
    expect(lib.classifyVerificationError({ code: "invalid_verification_code" })).toBe("wrong");
    expect(lib.classifyVerificationError({ code: "validation_error", status: 400 })).toBe("wrong");
  });
  it("maps an expired code", () => {
    expect(lib.classifyVerificationError({ code: "verification_code_expired" })).toBe("expired");
    expect(lib.classifyVerificationError({ code: "code_expired" })).toBe("expired");
    // the old link code, if the server still sends it, reads as expired — never as a link
    expect(lib.classifyVerificationError({ code: "verification_token_invalid" })).toBe("expired");
  });
  it("maps too many attempts to locked", () => {
    expect(lib.classifyVerificationError({ code: "verification_code_locked" })).toBe("locked");
    expect(lib.classifyVerificationError({ code: "too_many_attempts" })).toBe("locked");
    expect(lib.classifyVerificationError({ code: "verification_attempts_exceeded" })).toBe("locked");
  });
  it("maps anything else to other", () => {
    expect(lib.classifyVerificationError({ code: "network" })).toBe("other");
    expect(lib.classifyVerificationError(null)).toBe("other");
    expect(lib.classifyVerificationError({})).toBe("other");
  });
});

describe("the link flow is gone from this module", () => {
  it("exports no token-shaped helper and names no link endpoint", async () => {
    const fs = await import("node:fs");
    const source = fs.readFileSync(new URL("./emailVerification.js", import.meta.url), "utf8");
    // Comments may explain the removal; the CODE must not carry a token.
    const code = source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
    expect(code).not.toMatch(/\btoken\b/);
    expect(code).not.toMatch(/location\.hash|#token/);
    expect(code).not.toMatch(/verify-email.*token|token.*verify-email/);
  });
});
