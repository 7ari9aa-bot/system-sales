/**
 * Guard (HAMED, 2026-12-16): channels / notifications / security are
 * split one function per page, with no clutter and formal Arabic only.
 * Source-level pins so a future merge cannot quietly re-crowd a page or
 * reintroduce dialect copy in these areas.
 */
import fs from "node:fs";
import path from "node:path";
import { describe, expect, test } from "vitest";

const read = (rel) => fs.readFileSync(path.resolve(__dirname, rel), "utf8");

const CHANNELS = read("./ChannelsSettings.jsx");
const NOTIFICATIONS = read("./NotificationsSettings.jsx");
const SECURITY = read("./SecuritySettings.jsx");
const ACCOUNT = read("./AccountSettings.jsx");
const ROUTES = read("../../../components/settings/redesign/settingsRedesignRoutes.jsx");
const APP = read("../../../App.jsx");
const AR = read("../../../lib/i18n/ar.js");
const SEARCH_ENTRIES = read("./searchEntries.channels.js");
const SEARCH_INDEX = read("../../../components/settings/redesign/settingsSearchIndex.js");

describe("one function, one page (channels / notifications / security)", () => {
  test("every function has its own route in the route table and in App.jsx", () => {
    for (const route of [
      "/settings/channels/messenger-profile",
      "/settings/channels/whatsapp-templates",
      "/settings/channels/manual-connect",
      "/settings/notifications/events",
      "/settings/notifications/delivery",
      "/settings/notifications/sounds",
      "/settings/notifications/quiet-hours",
      "/settings/notifications/test",
      "/settings/security",
      "/settings/security/password",
      "/settings/security/two-factor",
      "/settings/security/screen-lock",
      "/settings/security/devices",
      "/settings/security/email",
      "/settings/security/policies",
      "/settings/security/privacy",
    ]) {
      expect(ROUTES, route).toContain(`"${route}"`);
      expect(APP, route).toContain(`path="${route}"`);
    }
  });

  test("each area page renders only its section's function", () => {
    expect(CHANNELS).toContain('section === "messenger"');
    expect(CHANNELS).toContain('section === "whatsapp-templates"');
    expect(CHANNELS).toContain('section === "manual"');
    for (const section of ["events", "delivery", "sounds", "quiet-hours", "test"]) {
      expect(NOTIFICATIONS).toContain(`section === "${section}"`);
    }
    for (const section of ["password", "two-factor", "screen-lock", "devices", "email", "policies", "privacy"]) {
      expect(SECURITY).toContain(`section === "${section}"`);
    }
  });

  test("security no longer crowds the account page", () => {
    expect(ACCOUNT).not.toContain('data-testid="rd-password-current"');
    expect(ACCOUNT).not.toContain('data-testid="rd-mfa-status"');
    expect(ACCOUNT).not.toContain('data-testid="rd-devices"');
    expect(ACCOUNT).toContain('to: "/settings/security"');
  });

  test("no note-only cards stand in for missing functions", () => {
    expect(CHANNELS).not.toContain("rd-quick-replies-note");
    expect(CHANNELS).not.toContain("rd-instagram-ice");
  });
});

describe("formal Arabic only in these areas", () => {
  const DIALECT = [
    "لسه", "مفيش", "عشان", "دلوقتي", "حاول تاني", "ليّا أنا", "للمحل كله",
    "ماينفعش", "مش هت", "هتسجّل", "الجهاز ده", "ابعت الكود", "جرّب تاني",
    "تشيل صورة", "موبايلك", "رقم تليفون", "شات الموقع", "لما ييجي",
    "الشات يعمل", "مقفول", "مقفولة", "ابعتلي", "أبداً", "ولا ملخص",
    "اللي تُنبَّه", "قبل ما مهلة", "للمحل كله",
  ];
  test("no dialect copy in the split pages' source", () => {
    for (const [name, source] of [
      ["ChannelsSettings", CHANNELS],
      ["NotificationsSettings", NOTIFICATIONS],
      ["SecuritySettings", SECURITY],
      ["AccountSettings", ACCOUNT],
    ]) {
      for (const word of DIALECT) {
        expect(source, `${name} contains dialect «${word}»`).not.toContain(word);
      }
    }
  });

  test("no dialect in the displayed Arabic copy for these areas", () => {
    // The dictionaries are what the owner actually reads; scanning only
    // page source let dialect keys (avatar confirm, search helpers)
    // ship behind formal fallbacks. Synonyms/stopwords are matching
    // terms, never displayed, so only labels/helpers/keys are scanned.
    const displayed = [
      ...AR.split("\n").filter((line) =>
        /^  "(rd\.(channels|notif|security|account|split)\.|rd\.search\.(rd-|security|notifications|channels)|notif\.|security\.|channels\.facebookRelink)/.test(line),
      ),
      ...SEARCH_ENTRIES.split("\n").filter((line) => /label:|helper:/.test(line)),
      ...SEARCH_INDEX.split("\n").filter((line) => /label:|helper:/.test(line)),
    ].join("\n");
    for (const word of DIALECT) {
      expect(displayed, `displayed copy contains dialect «${word}»`).not.toContain(word);
    }
  });

  test("owner-only tenant policy and personal notification pages stay guarded as such", () => {
    for (const route of ["/settings/security/screen-lock", "/settings/security/policies", "/settings/security/privacy"]) {
      expect(ROUTES).toContain(`path === "${route}"`);
    }
    expect(ROUTES).toContain('roles: ["owner"]');
    expect(ROUTES).toContain('path === "/settings/notifications/events"');
  });
});
