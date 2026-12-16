import { describe, expect, test } from "vitest";
import {
  extractWhatsAppSignupIds,
  friendlyChannelError,
  friendlySendError,
  tokenExpiryRelative,
  whatsappSignupExtras,
} from "./channelHelpers";

// UX S3: a bare date does not say how urgent the reconnect is.
describe("tokenExpiryRelative", () => {
  const now = new Date("2026-12-05T12:00:00Z").getTime();
  const day = 86_400_000;
  test("counts down in days, with Arabic day forms", () => {
    expect(tokenExpiryRelative(new Date(now + 3 * day).toISOString(), true, now)).toBe(
      "ينتهي خلال 3 أيام",
    );
    expect(tokenExpiryRelative(new Date(now + day).toISOString(), true, now)).toBe(
      "ينتهي خلال يوم واحد",
    );
    expect(tokenExpiryRelative(new Date(now + 2 * day).toISOString(), true, now)).toBe(
      "ينتهي خلال يومين",
    );
    expect(tokenExpiryRelative(new Date(now + 3 * day).toISOString(), false, now)).toBe(
      "expires in 3 days",
    );
  });
  test("counts up after expiry, including today", () => {
    expect(tokenExpiryRelative(new Date(now - 2 * day).toISOString(), true, now)).toBe(
      "انتهى منذ يومين",
    );
    expect(tokenExpiryRelative(new Date(now - 60_000).toISOString(), true, now)).toBe(
      "انتهى اليوم",
    );
    expect(tokenExpiryRelative(new Date(now - 2 * day).toISOString(), false, now)).toBe(
      "expired 2 days ago",
    );
  });
  test("an unparseable date says nothing", () => {
    expect(tokenExpiryRelative("not-a-date", true, now)).toBe("");
  });
});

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

// Settings-quality D23: channel errors the owner sees are Arabic, never raw
// English from the backend ("Messenger is not connected").
describe("friendlyChannelError (Arabic owner wording)", () => {
  test("not-connected maps to an Arabic connect-first sentence", () => {
    const shown = friendlyChannelError("Messenger is not connected", true);
    expect(shown).toContain("غير مربوط");
    expect(shown).not.toContain("Messenger is not connected");
  });
  test("token expiry / 24h window stay actionable Arabic", () => {
    expect(friendlyChannelError("OAuthException code 190 token expired", true)).toContain("أعد الربط");
    expect(friendlyChannelError("outside the 24 hour window", true)).toContain("٢٤ ساعة");
  });
  test("unknown English never reaches an Arabic screen verbatim", () => {
    const shown = friendlyChannelError("Something exploded upstream", true);
    expect(shown).not.toContain("exploded");
    expect(shown).toMatch(/[\u0600-\u06FF]/);
  });
  test("Arabic backend wording passes through; English UI keeps English", () => {
    expect(friendlyChannelError("القناة مقفولة من المسؤول", true)).toBe("القناة مقفولة من المسؤول");
    expect(friendlyChannelError("Messenger is not connected", false)).toContain("not connected");
  });
  test("internal config diagnostics never reach the banner, either language", () => {
    const leaks = [
      "WhatsApp connect is not configured on the server: set META_WHATSAPP_CONFIG_ID (see docs/META_SETUP.md).",
      "Meta OAuth is not configured on this server — set META_APP_ID, META_APP_SECRET and either META_OAUTH_REDIRECT_URI or API_PUBLIC_BASE_URL (see docs/META_SETUP.md).",
      "Invalid Scopes: instagram_basic",
      "redirect_uri mismatch",
    ];
    for (const raw of leaks) {
      for (const isAr of [true, false]) {
        const shown = friendlyChannelError(raw, isAr);
        expect(shown).not.toMatch(/META_|INSTAGRAM_APP|API_PUBLIC|docs\/|instagram_basic|redirect_uri/);
        expect(shown.length).toBeGreaterThan(10);
      }
    }
  });
});

// Embedded Signup is pinned to v4: on v5 app onboarding is on by default, which
// routed even the standard new-number journey into the coexistence flow Meta
// refuses for this app. Coexistence must be the explicit v4 opt-in only.
describe("whatsappSignupExtras", () => {
  test("standard journey launches plain v4 with no app onboarding", () => {
    expect(whatsappSignupExtras("cloud_api")).toEqual({ setup: {}, version: "v4" });
  });
  test("coexistence journey opts in via the v4 featureType", () => {
    expect(whatsappSignupExtras("coexistence")).toEqual({
      setup: {},
      version: "v4",
      featureType: "whatsapp_business_app_onboarding",
    });
  });
  test("never sends v5 or the legacy sessionInfoVersion", () => {
    for (const method of ["cloud_api", "coexistence"]) {
      const extras = whatsappSignupExtras(method);
      expect(extras.version).not.toBe("v5");
      expect(extras).not.toHaveProperty("sessionInfoVersion");
      expect(extras).not.toHaveProperty("features");
    }
  });
});

// v4 FINISH reports data.waba_id; v5 reported messaging_account_ids. Both read.
describe("extractWhatsAppSignupIds", () => {
  test("reads the v4 session shape", () => {
    expect(extractWhatsAppSignupIds({ waba_id: "111", phone_number_id: "222" })).toEqual({
      wabaId: "111",
      phoneNumberId: "222",
    });
  });
  test("still reads the v5 session shape", () => {
    expect(
      extractWhatsAppSignupIds({ messaging_account_ids: ["333"], phone_number_id: "444" }),
    ).toEqual({ wabaId: "333", phoneNumberId: "444" });
  });
});
