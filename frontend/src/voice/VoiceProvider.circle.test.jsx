/** VoiceProvider helpers for the floating circle (HAMED's spec, 2026-12-06):
 *  (a) the idle circle shows only on dashboard pages, for a signed-in user —
 *      never on login/register or the public site;
 *  (c) a full page load kills the WebRTC call, so the provider records a live
 *      call in sessionStorage and offers a reconnect instead of silently
 *      dropping it;
 *  (e) one elapsed timer, derived from liveSince, shared by the circle and
 *      the full-screen page.
 *
 *  Failing-first: none of these helpers exist on the old provider, which only
 *  rendered the pill while calling and kept a timer per component.
 */
import { describe, expect, it } from "vitest";

import {
  CIRCLE_DISMISSED_KEY,
  INTERRUPTED_CALL_KEY,
  callFailureFor,
  clearCircleDismissed,
  clearInterruptedCall,
  elapsedSince,
  readCircleDismissed,
  readInterruptedCall,
  shouldShowIdleVoiceCircle,
  writeCircleDismissed,
  writeInterruptedCall,
} from "./VoiceProvider";
import { MIC_ERROR_TEXT } from "./browserCall";

function fakeStorage() {
  const store = {};
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {
      store[k] = String(v);
    },
    removeItem: (k) => {
      delete store[k];
    },
  };
}

describe("shouldShowIdleVoiceCircle (a)", () => {
  const user = { id: "u1" };
  it("shows on dashboard pages for a signed-in user", () => {
    for (const path of ["/dashboard", "/sales-assistant", "/cashier", "/cashier/shifts", "/inbox", "/settings/agents", "/orders/123"]) {
      expect(shouldShowIdleVoiceCircle(path, user), path).toBe(true);
    }
  });

  it("never shows on auth or public pages", () => {
    for (const path of ["/login", "/register", "/", "/eg/ar", "/eg/ar/pricing", "/forgot-password", "/verify-email"]) {
      expect(shouldShowIdleVoiceCircle(path, user), path).toBe(false);
    }
  });

  it("never shows without a signed-in user", () => {
    expect(shouldShowIdleVoiceCircle("/dashboard", null)).toBe(false);
    expect(shouldShowIdleVoiceCircle("/dashboard", undefined)).toBe(false);
  });
});

describe("elapsedSince (e)", () => {
  it("is 0 with no call, and counts whole seconds from liveSince", () => {
    expect(elapsedSince(null, 1_000_000)).toBe(0);
    expect(elapsedSince(1_000_000 - 65_000, 1_000_000)).toBe(65);
    expect(elapsedSince(1_000_000 - 1_900, 1_000_000)).toBe(1);
  });
});

describe("interrupted-call marker (c)", () => {
  it("round-trips through storage under its key", () => {
    const storage = fakeStorage();
    writeInterruptedCall(storage, { threadId: "th-1", at: Date.now() });
    expect(storage.getItem(INTERRUPTED_CALL_KEY)).toContain("th-1");
    expect(readInterruptedCall(storage)).toEqual(
      expect.objectContaining({ threadId: "th-1" }),
    );
  });

  it("ignores a stale marker (older than 30 minutes)", () => {
    const storage = fakeStorage();
    writeInterruptedCall(storage, { threadId: "th-old", at: Date.now() - 31 * 60_000 });
    expect(readInterruptedCall(storage)).toBeNull();
  });

  it("clear removes it, and missing storage never throws", () => {
    const storage = fakeStorage();
    writeInterruptedCall(storage, { threadId: "th-1", at: Date.now() });
    clearInterruptedCall(storage);
    expect(readInterruptedCall(storage)).toBeNull();
    expect(() => readInterruptedCall(undefined)).not.toThrow();
    expect(() => writeInterruptedCall(undefined, { threadId: "x", at: 1 })).not.toThrow();
    expect(() => clearInterruptedCall(undefined)).not.toThrow();
  });
});

describe("dismissed-circle marker (HAMED 2026-12-07: the circle is dismissible)", () => {
  it("round-trips through storage under its key", () => {
    const storage = fakeStorage();
    expect(readCircleDismissed(storage)).toBe(false);
    writeCircleDismissed(storage);
    expect(storage.getItem(CIRCLE_DISMISSED_KEY)).toBe("1");
    expect(readCircleDismissed(storage)).toBe(true);
  });

  it("clear removes it, and missing storage never throws", () => {
    const storage = fakeStorage();
    writeCircleDismissed(storage);
    clearCircleDismissed(storage);
    expect(readCircleDismissed(storage)).toBe(false);
    expect(() => readCircleDismissed(undefined)).not.toThrow();
    expect(() => writeCircleDismissed(undefined)).not.toThrow();
    expect(() => clearCircleDismissed(undefined)).not.toThrow();
  });

  it("ignores a value that is not the dismissal flag", () => {
    const storage = fakeStorage();
    storage.setItem(CIRCLE_DISMISSED_KEY, "0");
    expect(readCircleDismissed(storage)).toBe(false);
  });
});

describe("callFailureFor (V1: silent connection failure)", () => {
  // The translator in tests returns the fallback, like the real one does
  // for a key with no translation.
  const t = (key, fallback) => fallback ?? key;

  it("is null while a call runs or when there is no failure", () => {
    expect(callFailureFor({ calling: true, micError: "", callError: "x" }, t)).toBeNull();
    expect(callFailureFor({ calling: false, micError: "", callError: null }, t)).toBeNull();
  });

  it("reports a connection failure with its message", () => {
    expect(
      callFailureFor({ calling: false, micError: "", callError: "تعذّر بدء المكالمة." }, t),
    ).toEqual({ kind: "connection", message: "تعذّر بدء المكالمة." });
  });

  it("reports a denied mic as mic_denied with the permission instruction", () => {
    const failure = callFailureFor(
      { calling: false, micError: "mic_denied", callError: "تعذّر بدء المكالمة." },
      t,
    );
    expect(failure.kind).toBe("mic_denied");
    expect(failure.message).toBe(MIC_ERROR_TEXT.mic_denied);
    expect(failure.message).toContain("أيقونة القفل");
  });

  it("reports other mic failures as mic, with the mic text", () => {
    for (const code of ["mic_missing", "mic_timeout", "mic_failed"]) {
      const failure = callFailureFor({ calling: false, micError: code, callError: null }, t);
      expect(failure.kind).toBe("mic");
      expect(failure.message).toBe(MIC_ERROR_TEXT[code]);
    }
  });
});
