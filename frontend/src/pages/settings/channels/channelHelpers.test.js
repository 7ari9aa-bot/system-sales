import { describe, expect, test } from "vitest";
import { friendlySendError } from "./channelHelpers";

// UX B1: the worker stores the provider's refusal verbatim; the bubble must
// show a sentence the owner can act on, never the raw JSON.
describe("friendlySendError", () => {
  const closedWindow =
    'whatsapp send failed: 400 {"error": {"message": "(#131030) Recipient has not messaged", "code": 131030}}';

  test("131030 names the closed 24h window and the template fix, in Arabic and English", () => {
    expect(friendlySendError(closedWindow, 131030, true)).toBe(
      "العميل لم يراسلك منذ أكثر من ٢٤ ساعة — أرسل قالبًا معتمدًا",
    );
    expect(friendlySendError(closedWindow, 131030, false)).toContain("approved template");
  });

  test("the code is recovered from the raw text when no errorCode is carried", () => {
    expect(friendlySendError(closedWindow, null, true)).toBe(
      "العميل لم يراسلك منذ أكثر من ٢٤ ساعة — أرسل قالبًا معتمدًا",
    );
  });

  test("131047 also points at the template, and 190 at reconnecting", () => {
    expect(friendlySendError("x", 131047, true)).toContain("قالبًا معتمدًا");
    expect(friendlySendError("x", 190, true)).toContain("أعد الربط");
    expect(friendlySendError("x", 190, false)).toContain("reconnect");
  });

  test("rate limits name the wait, in both languages", () => {
    expect(friendlySendError("x", 130429, true)).toContain("يحدّ من الإرسال مؤقتًا");
    expect(friendlySendError("rate limit exceeded", null, false)).toContain("rate-limiting");
  });

  test("unclassifiable provider JSON gets the generic sentence, never the JSON", () => {
    const raw = 'whatsapp send failed: 400 {"error": {"message": "weird", "code": 999999}}';
    const shown = friendlySendError(raw, 999999, true);
    expect(shown).toContain("فشل الإرسال");
    expect(shown).not.toContain("999999");
    expect(shown).not.toContain("{");
  });

  test("a failure the server wrote itself is already human-readable and shown as-is", () => {
    expect(friendlySendError("blocked by messaging policy: window", null, true)).toBe(
      "blocked by messaging policy: window",
    );
  });

  test("no reason at all falls back to the plain failure label", () => {
    expect(friendlySendError("", null, true)).toBe("فشل الإرسال");
    expect(friendlySendError(null, null, false)).toBe("Failed to send");
  });
});
