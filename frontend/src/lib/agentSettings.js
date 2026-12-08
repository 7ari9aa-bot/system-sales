/** Agent Settings data: the two agents, their defaults, and the API calls the
 *  settings page makes. The shared contract with the backend implementer:
 *
 *    GET  /ai/agents            -> [{id, kind, name, version, voice_id,
 *                                   voice_settings, personality, ...}]
 *    PATCH /ai/agents/{id}      (If-Match: "<version>") accepts voice_id,
 *                                   voice_settings {speed, auto_play, background,
 *                                   allow_interruptions}, personality {tone_preset,
 *                                   warmth, enthusiasm, emoji, answer_length,
 *                                   nickname, custom_instructions}, autonomy
 *                                   {refund, order_change, discount, address_change}
 *    GET  /voice/voices        -> [{id, label, language, region, presentation}]
 *    POST /voice/voices/{id}/preview -> audio/*, or {audio_url}
 *
 *  The tone presets and autonomy modes below are the backend validator's own
 *  enums (backend/app/modules/ai/personality.py): sending anything else is a
 *  422, so the frontend list MUST stay in step with that file.
 *
 *  The new agent-config fields ARE stored by the server now (migrations
 *  fe2026120513/fe2026120514) and ARE carried by GET /ai/agents
 *  (UX pass 2026-12-06, bug 3: the list serializer used to omit them, so
 *  the page concluded the server cannot save and disabled every save
 *  button). The save-verification below still reports a field as unstored
 *  when the re-read row comes back without it — that path is a safety net
 *  for an older server, not the normal case. Per-agent language has no
 *  backend field either, so the page does not offer it.
 *
 *  Two honest guards remain: `supportsAgentConfig` probes the rows the
 *  server actually returned — if the server does not carry
 *  voice_id/personality yet, the page says so and does not pretend a save
 *  persisted. `loadVoices` falls back to the published catalog in
 *  voiceCatalog.js when GET /voice/voices is not there yet.
 */

import { api, apiUrl, csrfToken } from "./api";
import { DEFAULT_VOICE_ID, VOICE_CATALOG, normalizeVoice } from "@/voice/voiceCatalog";

export const AGENT_KINDS = Object.freeze({
  reply: "customer",
  assistant: "sales_intelligence",
});

export const TONE_PRESETS = ["default", "professional", "friendly", "candid", "quirky", "efficient", "cynical"];
export const ANSWER_LENGTHS = ["concise", "standard", "thorough"];
export const CHARACTER_LEVELS = ["more", "default", "less"];
export const VOICE_SPEEDS = ["slow", "normal", "fast"];
export const AUTONOMY_ACTIONS = ["refund", "order_change", "discount", "address_change"];
export const AUTONOMY_MODES = ["confirm", "autonomous"];
// Facebook is deliberately absent: it is the Page posts/comments channel,
// not DMs (the Page's private messages are Messenger), so the reply agent
// has nothing to answer there. ChannelsSection names it with the reason
// instead of silently dropping it; backend CHANNEL_SLUGS matches.
export const CHANNEL_OPTIONS = ["whatsapp", "instagram", "messenger", "telegram", "webchat"];
export const PERSONALITY_MAX_CHARS = 5000;
/** The backend's own cap (backend/app/modules/ai/personality.py
 *  HANDOFF_RULES_MAX_CHARS): the textarea enforces it, so a long paste can
 *  never reach the server's 422. */
export const HANDOFF_RULES_MAX_CHARS = 5000;

/** The decisions HAMED already made: structured personality, voice per agent with
 *  marin as the default, Confirm-first for money actions, memory auto-save on. */
export function defaultPersonality() {
  return {
    tone_preset: "friendly",
    warmth: "default",
    enthusiasm: "default",
    emoji: "default",
    answer_length: "standard",
    nickname: "",
    custom_instructions: "",
  };
}

export function defaultVoiceSettings() {
  return { speed: "normal", auto_play: true, background: true, allow_interruptions: true };
}

export function defaultAutonomy() {
  return {
    refund: "confirm",
    order_change: "confirm",
    discount: "confirm",
    address_change: "confirm",
  };
}

export function normalizePersonality(raw) {
  const base = defaultPersonality();
  if (!raw || typeof raw !== "object") return base;
  return {
    tone_preset: TONE_PRESETS.includes(raw.tone_preset) ? raw.tone_preset : base.tone_preset,
    warmth: CHARACTER_LEVELS.includes(raw.warmth) ? raw.warmth : base.warmth,
    enthusiasm: CHARACTER_LEVELS.includes(raw.enthusiasm) ? raw.enthusiasm : base.enthusiasm,
    emoji: CHARACTER_LEVELS.includes(raw.emoji) ? raw.emoji : base.emoji,
    answer_length: ANSWER_LENGTHS.includes(raw.answer_length) ? raw.answer_length : base.answer_length,
    nickname: typeof raw.nickname === "string" ? raw.nickname : "",
    custom_instructions: typeof raw.custom_instructions === "string" ? raw.custom_instructions : "",
  };
}

export function normalizeVoiceSettings(raw) {
  const base = defaultVoiceSettings();
  if (!raw || typeof raw !== "object") return base;
  return {
    speed: VOICE_SPEEDS.includes(raw.speed) ? raw.speed : base.speed,
    auto_play: typeof raw.auto_play === "boolean" ? raw.auto_play : base.auto_play,
    background: typeof raw.background === "boolean" ? raw.background : base.background,
    allow_interruptions:
      typeof raw.allow_interruptions === "boolean" ? raw.allow_interruptions : base.allow_interruptions,
  };
}

export function normalizeAutonomy(raw) {
  const base = defaultAutonomy();
  if (!raw || typeof raw !== "object") return base;
  const out = { ...base };
  for (const action of AUTONOMY_ACTIONS) {
    if (AUTONOMY_MODES.includes(raw[action])) out[action] = raw[action];
  }
  return out;
}

/** Does the server row carry the new agent-config fields? Until the backend lands
 *  them, GET /ai/agents returns rows without voice_id/personality, and a PATCH
 *  would silently drop the new fields (Pydantic ignores unknown fields). */
export function supportsAgentConfig(rows) {
  const list = Array.isArray(rows) ? rows : [];
  return list.some((row) => row && ("voice_id" in row || "personality" in row || "voice_settings" in row));
}

export async function loadAgents(apiFn = api) {
  const rows = await apiFn("/ai/agents");
  return Array.isArray(rows) ? rows : [];
}

export function agentByKind(rows, kind) {
  return (Array.isArray(rows) ? rows : []).find((row) => row?.kind === kind) ?? null;
}

/** The registry's English default names, seeded as the agent name at
 *  provisioning (backend/app/modules/ai/core/provisioning.py, and the
 *  registry definitions). A name that is still exactly that default was
 *  never chosen by the owner, so the settings page shows the translated
 *  kind label instead of English inside the Arabic UI — an agent the owner
 *  renamed keeps its own name. */
export const DEFAULT_AGENT_NAMES = Object.freeze({
  sales_intelligence: "Sales Intelligence Agent",
  customer: "Customer Service Agent",
});

export function isDefaultAgentName(agent) {
  return !!agent && DEFAULT_AGENT_NAMES[agent?.kind] === agent?.name;
}

/** The server voice list when it answers; the published catalog when it does not
 *  (404 / not built yet). `fromServer` tells the picker which one it is showing. */
export async function loadVoices(apiFn = api) {
  try {
    const rows = await apiFn("/voice/voices");
    const voices = (Array.isArray(rows) ? rows : []).map(normalizeVoice).filter(Boolean);
    if (voices.length > 0) return { voices, fromServer: true };
  } catch {
    /* the endpoint is not there yet — the published catalog below is the fallback */
  }
  return { voices: [...VOICE_CATALOG], fromServer: false };
}

/** PATCH one agent with optimistic concurrency. Returns the updated row the
 *  server sent back, so the caller can read the new version off it. */
export async function patchAgent(apiFn, agent, body) {
  return apiFn(`/ai/agents/${agent.id}`, {
    method: "PATCH",
    body,
    headers: { "If-Match": `"${agent.version}"` },
  });
}

/** Publish one agent: POST /ai/agents/{id}/publish. Returns the published
 *  version the server minted (AgentVersionOut).
 *
 *  Saved is not live until published: the runtime executes the PUBLISHED
 *  version, not the live row, so a PATCH alone changes nothing the agent
 *  says or does. Publishing is idempotent for identical configuration —
 *  re-publishing unchanged settings returns the existing snapshot instead
 *  of minting a no-op version. */
export async function publishAgent(apiFn, agent) {
  return apiFn(`/ai/agents/${agent.id}/publish`, { method: "POST" });
}

/** Read an agent's published versions, newest first
 *  (GET /ai/agents/{id}/versions). Empty before the first publish. */
export async function loadPublishedVersions(apiFn, agent) {
  const rows = await apiFn(`/ai/agents/${agent.id}/versions`);
  return Array.isArray(rows) ? rows : [];
}

/** The live version is the newest published snapshot, or null when the
 *  agent was never published. */
export function latestPublishedVersion(versions) {
  const list = Array.isArray(versions) ? versions : [];
  return list.length > 0 ? list[0] : null;
}

/** Which page sections the saved row changed since the last publish.
 *
 *  The Synthflow pattern: the version tag reads "Draft · N changes" and a
 *  changes panel lists what the draft changes compared with the published
 *  version, so saved≠live is unmistakable. The comparison is per section, in
 *  page order, over the fields a published version actually snapshots
 *  (backend/app/modules/ai/versions.py) — the agent NAME is not one of them,
 *  so renaming takes effect without a publish and is never listed here.
 *
 *  Server normalisation must not read as a change: a stored null vs an empty
 *  dict/list vs a default-filled read are the same value, so dict fields are
 *  compared after the same normalisation the editors use, and empty
 *  handoff/channels values compare equal to null.
 *
 *  Returns [] when there is no published version yet (nothing to differ
 *  from — the bar shows "not published yet" instead) or when the rows match.
 */
export function diffAgentVsVersion(agent, version) {
  if (!agent || !version) return [];
  const sameText = (a, b) => (a ?? "") === (b ?? "");
  const sameBool = (a, b) => Boolean(a) === Boolean(b);
  const sameJson = (a, b) => JSON.stringify(a ?? {}) === JSON.stringify(b ?? {});
  const sameList = (a, b) => {
    const left = [...(a ?? [])].sort();
    const right = [...(b ?? [])].sort();
    return JSON.stringify(left) === JSON.stringify(right);
  };
  const changed = [];
  if (!sameJson(normalizePersonality(agent.personality), normalizePersonality(version.personality))) {
    changed.push("personality");
  }
  if (
    (agent.voice_id ?? null) !== (version.voice_id ?? null) ||
    !sameJson(normalizeVoiceSettings(agent.voice_settings), normalizeVoiceSettings(version.voice_settings))
  ) {
    changed.push("voice");
  }
  if (!sameBool(agent.memory_auto_save, version.memory_auto_save)) changed.push("memory");
  if (
    !sameJson(normalizeAutonomy(agent.autonomy), normalizeAutonomy(version.autonomy)) ||
    !sameText(agent.handoff_rules, version.handoff_rules)
  ) {
    changed.push("behaviour");
  }
  if (!sameList(agent.channels, version.channels)) changed.push("channels");
  if (
    (agent.model ?? null) !== (version.model ?? null) ||
    (agent.temperature ?? null) !== (version.temperature ?? null) ||
    (agent.max_output_tokens ?? null) !== (version.max_output_tokens ?? null) ||
    !sameJson(agent.run_limits, version.run_limits) ||
    // The prompts ride only on the detail route (GET /ai/agents/{id}): the
    // list row this diff reads never carries them, so comparing them here
    // would flag "advanced" on every agent, forever.
    ("system_prompt" in agent && !sameText(agent.system_prompt, version.system_prompt)) ||
    ("persona_prompt" in agent && !sameText(agent.persona_prompt, version.persona_prompt))
  ) {
    changed.push("advanced");
  }
  return changed;
}

/** A voice preview: POST /voice/voices/{id}/preview. The server answers with raw
 *  audio or {audio_url}; either way the caller gets a playable URL (an object URL
 *  for raw audio, which the caller must revoke) or null when the server has no
 *  preview for this voice yet.
 *
 *  The POST carries the double-submit CSRF token like every other mutation:
 *  the browser session is cookie-authenticated, and the server refuses a
 *  cookie POST without X-CSRF-Token (403) before any synthesis runs — a
 *  missing header used to report every voice as "no sample available". */
export async function fetchVoicePreviewUrl(id, { fetchImpl = fetch } = {}) {
  const response = await fetchImpl(apiUrl(`/voice/voices/${encodeURIComponent(id)}/preview`), {
    method: "POST",
    credentials: "include",
    headers: {
      ...(csrfToken() ? { "X-CSRF-Token": csrfToken() } : {}),
    },
  });
  if (!response.ok) return null;
  const type = response.headers?.get?.("content-type") ?? "";
  if (type.includes("audio/")) {
    const blob = await response.blob();
    return URL.createObjectURL(blob);
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    return null;
  }
  if (data && typeof data.audio_url === "string" && data.audio_url) return data.audio_url;
  return null;
}

/** The memory_updated list a chat turn carries: [{id, content}]. Empty when the
 *  turn saved nothing — the notice only renders for a non-empty list. */
export function memoryUpdatedOf(message) {
  const list = message?.memory_updated;
  if (!Array.isArray(list)) return [];
  return list.filter((item) => item && typeof item.content === "string" && item.content.trim());
}

/** Subset check for save verification: every key the section sent must be
 *  present with the same value in the re-read row. Extra keys the server adds
 *  (defaults, versions) do not count against it. */
export function matchesSubset(stored, sent) {
  if (sent === undefined) return true;
  if (stored === undefined || stored === null) return false;
  if (typeof sent !== "object" || sent === null) return stored === sent;
  if (typeof stored !== "object" || stored === null) return false;
  return Object.keys(sent).every((key) => matchesSubset(stored[key], sent[key]));
}

export { DEFAULT_VOICE_ID };
