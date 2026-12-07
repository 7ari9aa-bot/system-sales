import { describe, expect, it } from "vitest";
import { BUILTIN_TONES } from "@/lib/notificationSounds";
import { loadSoundLibrary } from "@/lib/soundAssets";

describe("the sound library, before the sound files land", () => {
  it("falls back to the built-in eleven tones with no audio URL anywhere", () => {
    const { tones, urlForTone } = loadSoundLibrary({ manifestModules: {}, audioModules: {} });
    expect(tones.map((t) => t.id)).toEqual(BUILTIN_TONES.map((t) => t.id));
    for (const tone of tones) expect(urlForTone(tone)).toBeNull();
  });
});

describe("the sound library, once the sound worker's manifest lands", () => {
  const manifest = [
    { id: "whatsapp-bubble", channel: "whatsapp", name_ar: "فقاعة", name_en: "Bubble", default: true, file: "whatsapp-bubble.mp3", duration_s: 0.5, licence: "FIHRIST original", source: "in-house" },
    { id: "messenger-ding", channel: "messenger", name_ar: "رنة", name_en: "Ding", default: true, file: "messenger-ding.mp3", duration_s: 0.6, licence: "FIHRIST original", source: "in-house" },
  ];
  const modules = { "/src/assets/notification-sounds/sounds.json": { default: manifest } };
  const audios = {
    "/src/assets/notification-sounds/whatsapp-bubble.mp3": "/assets/whatsapp-bubble-abc.mp3",
    "/src/assets/notification-sounds/messenger-ding.ogg": "/assets/messenger-ding-def.ogg",
  };

  it("reads the tones from the manifest instead of the built-in table", () => {
    const { tones } = loadSoundLibrary({ manifestModules: modules, audioModules: audios });
    expect(tones).toEqual(manifest);
  });

  it("resolves a tone's file to its bundled URL, falling back across extensions", () => {
    const { tones, urlForTone } = loadSoundLibrary({ manifestModules: modules, audioModules: audios });
    expect(urlForTone(tones[0])).toBe("/assets/whatsapp-bubble-abc.mp3");
    // The manifest names an .mp3 but only an .ogg was bundled: the tone still resolves.
    expect(urlForTone(tones[1])).toBe("/assets/messenger-ding-def.ogg");
  });

  it("prefers the .mp3 when several extensions of one tone are bundled", () => {
    const both = {
      ...audios,
      "/src/assets/notification-sounds/messenger-ding.mp3": "/assets/messenger-ding-mp3.mp3",
    };
    const { tones, urlForTone } = loadSoundLibrary({ manifestModules: modules, audioModules: both });
    expect(urlForTone(tones[1])).toBe("/assets/messenger-ding-mp3.mp3");
  });

  it("accepts a manifest wrapped in an object, and drops entries with no id or file", () => {
    const wrapped = { "/m/sounds.json": { default: { tones: [...manifest, { channel: "whatsapp" }, { id: "x" }] } } };
    const { tones } = loadSoundLibrary({ manifestModules: wrapped, audioModules: audios });
    expect(tones.map((t) => t.id)).toEqual(["whatsapp-bubble", "messenger-ding"]);
  });

  it("falls back to the built-in table when the manifest is empty", () => {
    const { tones } = loadSoundLibrary({ manifestModules: { "/m/s.json": { default: [] } }, audioModules: {} });
    expect(tones.map((t) => t.id)).toEqual(BUILTIN_TONES.map((t) => t.id));
  });
});
