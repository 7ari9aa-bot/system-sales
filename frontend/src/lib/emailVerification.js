import { publicApi } from "@/lib/api";

/**
 * Email verification by CODE (HAMED, 2026-12-07, design §11): the magic
 * LINK is cancelled entirely. A short numeric code is sent to the email and
 * typed into the app. Covers signup verification AND the change-email step.
 *
 * CONTRACT (this file is the ONE place that names the endpoints — the
 * backend worker owns the code endpoints and documents any shape change
 * here, so the UI never hard-codes a second copy):
 *   POST /auth/verify-email        {email, code}        (was: {token})
 *     -> {verified, session: TokenPair|null, sign_in_required}: proving
 *        the inbox opens the session (straight to setup); session is
 *        null + sign_in_required when MFA / a 2FA policy / the workspace
 *        lifecycle refuses a code-only sign-in.
 *   POST /auth/resend-verification  {email, captcha_token?}
 *   POST /auth/email-change/confirm {code, email}       (was: {token})
 *   POST /auth/email-change/resend  {email}
 * The code is single-use, time-limited and rate-limited server-side (resend
 * cooldown + max attempts → lockout); the raw code is never logged or
 * stored in plaintext. Code length / cooldown follow the big-platform
 * pattern: 6 digits (Google, GitHub, Stripe, WhatsApp), 60s resend
 * cooldown. No fragment, no token, no link anywhere in this module.
 */

export const VERIFICATION_CODE_LENGTH = 6;
export const VERIFICATION_CODE_PATTERN = /^[0-9]{6}$/;
export const RESEND_COOLDOWN_SECONDS = 60;
// Code lifetime the UI states to the user (UX-pass finding 9: the screen
// used to say only "a few minutes"). Backend owns it —
// VERIFICATION_CODE_TTL = timedelta(minutes=10) in verification_codes.py —
// and uxSignupC.contract.test.js pins this copy to that constant.
export const VERIFICATION_CODE_TTL_MINUTES = 10;

/** True only for a submittable code: exactly 6 digits. */
export function isCompleteCode(value) {
  return typeof value === "string" && VERIFICATION_CODE_PATTERN.test(value);
}

/** What typing produces: digits only, capped at 6 (same sanitising the
 *  login MFA input already does for its 6-digit code). */
export function sanitiseCode(value) {
  if (typeof value !== "string") return "";
  // Arabic-Indic (٠١٢٣) and Extended Arabic-Indic (۰۱۲۳) digits from Arabic
  // keyboards normalise to ASCII instead of silently vanishing (A22).
  const normalised = value
    .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0));
  return normalised.replace(/\D/g, "").slice(0, VERIFICATION_CODE_LENGTH);
}

/** Seconds left before the resend button unlocks. Never negative. */
export function cooldownRemainingSeconds(lastSentAtMs, nowMs = Date.now()) {
  if (!lastSentAtMs) return 0;
  const elapsed = Math.floor((nowMs - lastSentAtMs) / 1000);
  return Math.max(0, RESEND_COOLDOWN_SECONDS - elapsed);
}

/** Submit the code the user typed. Never sends a token. */
export async function verifyEmailCode({ email, code }) {
  if (!isCompleteCode(code)) {
    throw new Error("A verification code is 6 digits.");
  }
  const address = typeof email === "string" ? email.trim() : "";
  return publicApi("/auth/verify-email", { body: { email: address, code } });
}

/** Ask for a fresh code. Deliberately neutral server-side (202 always);
 *  the UI still runs its own 60s cooldown so the button cannot be hammered. */
export async function resendVerificationCode({ email, captchaToken }) {
  const address = typeof email === "string" ? email.trim() : "";
  const body = { email: address };
  if (captchaToken) body.captcha_token = captchaToken;
  return publicApi("/auth/resend-verification", { body });
}

/** Submit the code sent to the NEW address for an email change. The
 *  inbox address is REQUIRED: it is whose guess budget the attempt counts
 *  against server-side — a code with no inbox named was never counted. */
export async function confirmEmailChangeCode({ code, email }) {
  if (!isCompleteCode(code)) {
    throw new Error("A verification code is 6 digits.");
  }
  const address = typeof email === "string" ? email.trim() : "";
  if (!address) {
    throw new Error("The inbox the code was sent to is required.");
  }
  return publicApi("/auth/email-change/confirm", { body: { code, email: address } });
}

/** Ask for a fresh code for the pending new address. */
export async function resendEmailChangeCode({ email }) {
  const address = typeof email === "string" ? email.trim() : "";
  return publicApi("/auth/email-change/resend", { body: { email: address } });
}

const WRONG_CODES = new Set(["verification_code_invalid", "invalid_verification_code", "verification_code_mismatch"]);
const EXPIRED_CODES = new Set(["verification_code_expired", "code_expired", "verification_token_invalid"]);
const LOCKED_CODES = new Set(["verification_code_locked", "too_many_attempts", "verification_attempts_exceeded"]);

/** Which plain-Arabic state a failed verify/resend is: "wrong" (try again),
 *  "expired" (ask for a fresh code), "locked" (too many attempts — ask
 *  later), or "other". The old link code reads as expired, never as a link. */
export function classifyVerificationError(error) {
  const code = error && typeof error === "object" ? error.code : null;
  if (WRONG_CODES.has(code)) return "wrong";
  if (EXPIRED_CODES.has(code)) return "expired";
  if (LOCKED_CODES.has(code)) return "locked";
  if (code === "validation_error" && error?.status === 400) return "wrong";
  return "other";
}
