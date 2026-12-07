import { describe, it, expect } from "vitest";
import ar from "./ar";
import en from "./en";

// B5 (UX pass 2026-12-06): the language/formatting items — the inbox empty
// state was English-only, the sidebar/header carried untranslated labels, and
// the agent page spoke colloquial Arabic. Both locales must carry every key.
describe("B5 i18n keys", () => {
  it("the inbox empty state is translated in both locales and points at channels", () => {
    for (const dict of [ar, en]) {
      expect(dict["inbox.noConnectedChannels"]).toBeTruthy();
      expect(dict["inbox.noConnectedChannels"]).not.toBe("inbox.noConnectedChannels");
      expect(dict["inbox.connectChannel"]).toBeTruthy();
      expect(dict["inbox.connectChannel"]).not.toBe("inbox.connectChannel");
    }
    expect(ar["inbox.noConnectedChannels"]).not.toContain("Connect a channel");
    expect(en["inbox.noConnectedChannels"]).toContain("connect a channel");
  });

  it("the sidebar and the header are localised, not English in Arabic", () => {
    expect(ar["nav.website"]).toBe("موقعي");
    expect(en["nav.website"]).toBe("My Website");
    expect(ar["app.tagline"]).toBe("لوحة القيادة");
    expect(en["app.tagline"]).toBe("Cockpit");
  });

  it("the agent voice-gender lines speak fuṣḥā, not colloquial Arabic", () => {
    const keys = [
      "agentSettings.personality.voiceGender.feminine",
      "agentSettings.personality.voiceGender.masculine",
      "agentSettings.personality.voiceGender.neutral",
      "agentSettings.voice.speaksAs.feminine",
      "agentSettings.voice.speaksAs.masculine",
      "agentSettings.voice.speaksAs.neutral",
    ];
    for (const key of keys) {
      expect(ar[key]).toContain("يتحدث");
      expect(ar[key]).not.toContain("بيتكلم");
      expect(ar[key]).not.toContain("هيتكلم");
    }
    expect(ar["agentSettings.personality.voiceGender.unknown"]).toContain("غير معروفة");
    expect(ar["agentSettings.personality.voiceGender.unknown"]).not.toContain("مش");
    expect(ar["agentSettings.voice.speaksAs.unknown"]).toContain("غير معروفة");
    expect(ar["agentSettings.voice.speaksAs.unknown"]).not.toContain("مش");
  });

  it("page-sweep C keys are gone with their pages (2026-12-07 deletion)", () => {
    // 2026-12-07: the reply-templates page and the five notification pages
    // are deleted, so the keys that page-sweep C added for them must go too —
    // a key no screen reads is a dead key. The unified notifications page
    // reads notif.* and settings.notifications, not these.
    const keys = [
      "settings.customers.templates.desc",
      "settings.customers.templates.empty",
      "settings.customers.templates.loading",
      "settings.customers.templates.loadError",
      "settings.customers.templates.whereToEdit",
      "settings.notifications.subtitle",
    ];
    for (const key of keys) {
      expect(ar[key]).toBeUndefined();
      expect(en[key]).toBeUndefined();
    }
  });
});
