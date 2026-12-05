import { describe, expect, it, vi } from "vitest";
import {
  AUTONOMY_MODES,
  TONE_PRESETS,
  defaultAutonomy,
  defaultPersonality,
  defaultVoiceSettings,
  loadVoices,
  matchesSubset,
  memoryUpdatedOf,
  normalizeAutonomy,
  normalizePersonality,
  normalizeVoiceSettings,
  supportsAgentConfig,
} from "./agentSettings";
import { VOICE_CATALOG } from "@/voice/voiceCatalog";

describe("agent settings defaults (HAMED's decisions)", () => {
  it("defaults to a friendly tone, standard length, marin, Confirm-first, auto-save on", () => {
    expect(defaultPersonality().tone_preset).toBe("friendly");
    expect(defaultPersonality().answer_length).toBe("standard");
    // No language in the personality: the backend has no field for it.
    expect("language" in defaultPersonality()).toBe(false);
    expect(defaultVoiceSettings()).toEqual({
      speed: "normal",
      auto_play: true,
      background: true,
      allow_interruptions: true,
    });
    expect(defaultAutonomy()).toEqual({
      refund: "confirm",
      order_change: "confirm",
      discount: "confirm",
      address_change: "confirm",
    });
  });

  it("uses the backend validator's own enums for tone and autonomy", () => {
    // backend/app/modules/ai/personality.py: anything else is a 422.
    expect(TONE_PRESETS).toEqual([
      "default",
      "professional",
      "friendly",
      "candid",
      "quirky",
      "efficient",
      "cynical",
    ]);
    expect(AUTONOMY_MODES).toEqual(["confirm", "autonomous"]);
  });

  it("normalises a stored personality and refuses unknown values", () => {
    const out = normalizePersonality({
      tone_preset: "robot",
      warmth: "more",
      answer_length: "thorough",
      nickname: "فيه",
      custom_instructions: "x".repeat(6000),
    });
    expect(out.tone_preset).toBe("friendly");
    expect(out.warmth).toBe("more");
    expect(out.answer_length).toBe("thorough");
    expect(out.nickname).toBe("فيه");
    expect(normalizePersonality(null).tone_preset).toBe("friendly");
    expect(normalizeVoiceSettings({ speed: "warp" }).speed).toBe("normal");
    expect(normalizeAutonomy({ refund: "autonomous", discount: "nope" })).toEqual({
      refund: "autonomous",
      order_change: "confirm",
      discount: "confirm",
      address_change: "confirm",
    });
  });
});

describe("server capability probe", () => {
  it("is false until the server carries the new agent-config fields", () => {
    expect(supportsAgentConfig([])).toBe(false);
    expect(supportsAgentConfig([{ id: "1", kind: "customer", name: "A" }])).toBe(false);
    expect(supportsAgentConfig([{ id: "1", kind: "customer", voice_id: null }])).toBe(true);
    expect(supportsAgentConfig([{ id: "1", kind: "customer", personality: {} }])).toBe(true);
  });

  it("falls back to the published catalog when GET /voice/voices is not there yet", async () => {
    const failing = vi.fn(async () => {
      throw new Error("404");
    });
    const fallback = await loadVoices(failing);
    expect(fallback.fromServer).toBe(false);
    expect(fallback.voices).toHaveLength(VOICE_CATALOG.length);

    const ok = vi.fn(async () => [{ id: "marin", label: "Marin", language: "English", region: "Neutral", presentation: "feminine" }]);
    const live = await loadVoices(ok);
    expect(live.fromServer).toBe(true);
    expect(live.voices).toEqual([
      { id: "marin", label: "Marin", language: "English", region: "Neutral", presentation: "feminine" },
    ]);
  });
});

describe("memory_updated and save verification", () => {
  it("reads the memory list off a turn response, and nothing when there is none", () => {
    expect(memoryUpdatedOf({ memory_updated: [{ id: "1", content: "يحب القهوة" }, { id: "2", content: "  " }] })).toEqual([
      { id: "1", content: "يحب القهوة" },
    ]);
    expect(memoryUpdatedOf({})).toEqual([]);
    expect(memoryUpdatedOf(null)).toEqual([]);
  });

  it("matches a subset of the re-read row, ignoring extra server keys", () => {
    expect(matchesSubset({ voice_id: "marin", version: 3 }, { voice_id: "marin" })).toBe(true);
    expect(matchesSubset({ voice_id: "pearl" }, { voice_id: "marin" })).toBe(false);
    expect(matchesSubset({ personality: { tone_preset: "friendly", extra: 1 } }, { personality: { tone_preset: "friendly" } })).toBe(true);
    expect(matchesSubset({}, { voice_id: "marin" })).toBe(false);
    expect(matchesSubset(null, { voice_id: "marin" })).toBe(false);
  });
});
