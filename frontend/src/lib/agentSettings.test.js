import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  AUTONOMY_MODES,
  TONE_PRESETS,
  defaultAutonomy,
  defaultPersonality,
  defaultVoiceSettings,
  diffAgentVsVersion,
  fetchVoicePreviewUrl,
  isDefaultAgentName,
  latestPublishedVersion,
  loadPublishedVersions,
  loadVoices,
  matchesSubset,
  memoryUpdatedOf,
  normalizeAutonomy,
  normalizePersonality,
  normalizeVoiceSettings,
  publishAgent,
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
      { id: "marin", label: "Marin", labelAr: "مارين", language: "English", region: "Neutral", presentation: "feminine" },
    ]);
  });

  it("reads the server catalog (38 voices) when GET /voice/voices answers", async () => {
    // UX pass 2026-12-06, bug 3: the page showed only the 8-voice curated
    // shortlist. The server list is the full 38-voice GPT-Live catalog —
    // the page must read it, not the fallback, so the picker can show all.
    const serverRows = VOICE_CATALOG.map((v) => ({
      id: v.id,
      label: v.label,
      language: v.language,
      region: v.region,
      presentation: v.presentation,
    }));
    const apiFn = vi.fn(async () => serverRows);
    const live = await loadVoices(apiFn);
    expect(apiFn).toHaveBeenCalledWith("/voice/voices");
    expect(live.fromServer).toBe(true);
    expect(live.voices).toHaveLength(38);
    expect(live.voices.map((v) => v.id)).toEqual(serverRows.map((v) => v.id));
  });

  it("knows the registry default names, so the page can translate them", () => {
    expect(
      isDefaultAgentName({ kind: "sales_intelligence", name: "Sales Intelligence Agent" }),
    ).toBe(true);
    expect(isDefaultAgentName({ kind: "customer", name: "Customer Service Agent" })).toBe(true);
    expect(isDefaultAgentName({ kind: "sales_intelligence", name: "مساعد المتجر" })).toBe(false);
    expect(isDefaultAgentName({ kind: "sales_intelligence", name: "My Assistant" })).toBe(false);
    expect(isDefaultAgentName(null)).toBe(false);
  });

  it("publishes through POST /ai/agents/{id}/publish and returns the version", async () => {
    const apiFn = vi.fn(async () => ({ id: "v1", agent_id: "a1", version: 2, status: "published" }));
    const out = await publishAgent(apiFn, { id: "a1", kind: "sales_intelligence" });
    expect(apiFn).toHaveBeenCalledWith("/ai/agents/a1/publish", { method: "POST" });
    expect(out.version).toBe(2);
  });

  it("reads the published versions newest-first, and the latest is the live one", async () => {
    const apiFn = vi.fn(async () => [
      { id: "v2", agent_id: "a1", version: 2, status: "published" },
      { id: "v1", agent_id: "a1", version: 1, status: "published" },
    ]);
    const rows = await loadPublishedVersions(apiFn, { id: "a1" });
    expect(apiFn).toHaveBeenCalledWith("/ai/agents/a1/versions");
    expect(rows).toHaveLength(2);
    expect(latestPublishedVersion(rows).version).toBe(2);
    expect(latestPublishedVersion([])).toBe(null);
  });
});

describe("published-vs-draft diff", () => {
  const live = {
    voice_id: "marin",
    voice_settings: { speed: "slow", auto_play: false, background: true, allow_interruptions: true },
    personality: { tone_preset: "friendly", warmth: "more", enthusiasm: "default", emoji: "default", answer_length: "standard", nickname: "", custom_instructions: "" },
    autonomy: { refund: "confirm", order_change: "confirm", discount: "confirm", address_change: "confirm" },
    memory_auto_save: true,
    handoff_rules: "",
    channels: ["whatsapp"],
    model: "gpt-4o",
    temperature: 0.7,
    max_output_tokens: null,
    run_limits: {},
  };
  const published = { ...live, version: 1, status: "published" };

  it("is empty when the saved row matches the published snapshot", () => {
    expect(diffAgentVsVersion(live, published)).toEqual([]);
  });

  it("names the section each changed field belongs to, in page order", () => {
    const changed = diffAgentVsVersion(
      { ...live, voice_id: "pearl", personality: { ...live.personality, tone_preset: "professional" }, channels: ["whatsapp", "telegram"], autonomy: { ...live.autonomy, refund: "autonomous" }, memory_auto_save: false },
      published,
    );
    expect(changed).toEqual(["personality", "voice", "memory", "behaviour", "channels"]);
  });

  it("ignores server normalisation: empty vs null, missing vs defaulted keys", () => {
    // The server stores {} where the row had null, and fills defaults on read.
    const stored = { ...live, personality: { tone_preset: "friendly" }, voice_settings: {}, handoff_rules: null, channels: null };
    const snap = { ...published, personality: { tone_preset: "friendly", warmth: "default", enthusiasm: "default", emoji: "default", answer_length: "standard", nickname: "", custom_instructions: "" }, voice_settings: { speed: "normal", auto_play: true, background: true, allow_interruptions: true }, handoff_rules: "", channels: [] };
    expect(diffAgentVsVersion(stored, snap)).toEqual([]);
  });

  it("reports model and limits under advanced, and nothing when there is no version", () => {
    expect(diffAgentVsVersion({ ...live, temperature: 0.9 }, published)).toEqual(["advanced"]);
    expect(diffAgentVsVersion(live, null)).toEqual([]);
    expect(diffAgentVsVersion(null, published)).toEqual([]);
  });
});

describe("voice preview fetch (V1: CSRF)", () => {
  // Live 2026-12-06: every voice preview failed in production with "sample
  // not available", including the TTS-backed ones. The preview POST went out
  // on raw fetch WITHOUT the X-CSRF-Token header, and the backend refuses
  // cookie-authenticated POSTs without it (403) before any TTS call — so the
  // request never reached the synthesis path at all. Backend tests never
  // caught it: they call the route function directly, with no HTTP, no auth
  // and no CSRF.
  let cookie = "";
  beforeEach(() => {
    cookie = "csrf_token=abc123";
    vi.stubGlobal("document", {
      get cookie() {
        return cookie;
      },
      set cookie(v) {
        cookie = v;
      },
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the double-submit CSRF token on the preview POST", async () => {
    const fetchImpl = vi.fn(async () => ({
      ok: true,
      headers: { get: () => "application/json" },
      json: async () => ({ audio_url: "https://cdn.example.com/marin.mp3" }),
    }));
    const url = await fetchVoicePreviewUrl("marin", { fetchImpl });
    expect(url).toBe("https://cdn.example.com/marin.mp3");
    expect(fetchImpl).toHaveBeenCalledWith(
      expect.stringContaining("/voice/voices/marin/preview"),
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        headers: expect.objectContaining({ "X-CSRF-Token": "abc123" }),
      }),
    );
  });

  it("returns null when the server refuses the preview", async () => {
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 403 }));
    await expect(fetchVoicePreviewUrl("pearl", { fetchImpl })).resolves.toBeNull();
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
