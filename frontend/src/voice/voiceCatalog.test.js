import { describe, expect, it } from "vitest";
import {
  CURATED_VOICE_IDS,
  DEFAULT_VOICE_ID,
  VOICE_CATALOG,
  normalizeVoice,
  shortlistFirst,
  voiceById,
} from "./voiceCatalog";

describe("voice catalog", () => {
  it("lists the full 38 GPT-Live voices, default first", () => {
    expect(VOICE_CATALOG).toHaveLength(38);
    expect(VOICE_CATALOG[0].id).toBe(DEFAULT_VOICE_ID);
    expect(VOICE_CATALOG[0].id).toBe("marin");
    // The 9 voices the in-code catalog was missing.
    for (const id of ["alloy", "ash", "ballad", "cedar", "coral", "echo", "sage", "shimmer", "verse"]) {
      expect(voiceById(VOICE_CATALOG, id)?.id).toBe(id);
    }
    // No ChatGPT-app names: those are not API voices.
    for (const id of ["arbor", "breeze", "cove", "ember", "juniper", "maple", "sol", "spruce", "vale"]) {
      expect(voiceById(VOICE_CATALOG, id)).toBeNull();
    }
    expect(new Set(VOICE_CATALOG.map((v) => v.id)).size).toBe(38);
  });

  it("carries an Arabic transliteration for every voice name (finding 13)", () => {
    for (const voice of VOICE_CATALOG) {
      expect(voice.labelAr, voice.id).toMatch(/[\u0600-\u06FF]/);
    }
    expect(voiceById(VOICE_CATALOG, "marin").labelAr).toBe("مارين");
  });

  it("puts the curated shortlist first and never drops the rest", () => {
    const { curated, rest, all } = shortlistFirst(VOICE_CATALOG);
    expect(curated.map((v) => v.id)).toEqual(CURATED_VOICE_IDS);
    expect(all).toHaveLength(38);
    expect(rest).toHaveLength(38 - CURATED_VOICE_IDS.length);
    expect(new Set(all.map((v) => v.id)).size).toBe(38);
  });

  it("keeps a server voice the shortlist does not know, after the shortlist", () => {
    const extra = { id: "brand-new", label: "Brand New", language: "English", region: "Neutral", presentation: null };
    const { curated, all } = shortlistFirst([...VOICE_CATALOG, extra]);
    expect(curated[0].id).toBe("marin");
    expect(all.at(-1).id).toBe("brand-new");
  });

  it("normalises server rows and refuses rows without an id", () => {
    expect(normalizeVoice({ id: "marin", label: "Marin", language: "English", region: "Neutral", presentation: "feminine" })).toEqual({
      id: "marin",
      label: "Marin",
      labelAr: "مارين",
      language: "English",
      region: "Neutral",
      presentation: "feminine",
    });
    expect(normalizeVoice({ id: "  ", label: "Blank" })).toBeNull();
    expect(normalizeVoice(null)).toBeNull();
    expect(normalizeVoice({ id: "echo", presentation: "other" }).presentation).toBeNull();
  });

  it("carries the backend-verified presentation for the nine newer voices", () => {
    // backend/app/modules/voice/application/voice_profile.py, verified 2026-12-05.
    expect(voiceById(VOICE_CATALOG, "cedar")?.presentation).toBe("masculine");
    expect(voiceById(VOICE_CATALOG, "coral")?.presentation).toBe("feminine");
    expect(voiceById(VOICE_CATALOG, "echo")?.presentation).toBe("masculine");
    expect(voiceById(VOICE_CATALOG, "shimmer")?.presentation).toBe("feminine");
    for (const id of ["alloy", "ash", "ballad", "sage", "verse"]) {
      expect(voiceById(VOICE_CATALOG, id)?.presentation).toBe("neutral");
    }
    // Neutral is a documented value, not a missing one.
    expect(normalizeVoice({ id: "alloy", presentation: "neutral" }).presentation).toBe("neutral");
  });
});
