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
  INTERRUPTED_CALL_KEY,
  clearInterruptedCall,
  elapsedSince,
  readInterruptedCall,
  shouldShowIdleVoiceCircle,
  writeInterruptedCall,
} from "./VoiceProvider";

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
