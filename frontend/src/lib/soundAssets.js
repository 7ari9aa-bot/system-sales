/**
 * The notification-sound library: the shipped manifest + bundled audio files.
 *
 * The sound worker owns `frontend/src/assets/notification-sounds/`: one
 * `sounds.json` manifest (`{id, channel, name_ar, name_en, default, file,
 * duration_s, licence, source}` per tone) and one audio file per tone
 * (.mp3, fallback .ogg/.wav). This module reads them through Vite's glob —
 * the manifest is the truth when it exists, and the built-in table
 * (`BUILTIN_TONES`, same ids, same defaults, same filenames) is the fallback
 * until the files land, so the picker and the bell never hardcode the list
 * and never break on a missing directory: a glob with no matches is empty,
 * not an error.
 *
 * `loadSoundLibrary` takes the glob results so tests can pass their own
 * maps; with no arguments it uses this module's globs.
 */

import { BUILTIN_TONES } from "@/lib/notificationSounds";

const manifestModules = import.meta.glob("../assets/notification-sounds/sounds.json", {
  eager: true,
});
const audioModules = import.meta.glob("../assets/notification-sounds/*.{mp3,ogg,wav}", {
  eager: true,
  query: "?url",
  import: "default",
});

const EXT_RANK = { ".mp3": 0, ".ogg": 1, ".wav": 2 };

function baseName(file) {
  const name = String(file || "").split("/").pop() || "";
  return name.replace(/\.(mp3|ogg|wav)$/i, "");
}

function manifestTones(raw) {
  const list = Array.isArray(raw) ? raw : raw?.tones || raw?.sounds || [];
  if (!Array.isArray(list)) return [];
  return list.filter(
    (t) => t && typeof t.id === "string" && t.id
      && typeof t.channel === "string" && t.channel
      && typeof t.file === "string" && t.file,
  );
}

export function loadSoundLibrary({ manifestModules: manifests = manifestModules, audioModules: audios = audioModules } = {}) {
  const byBase = new Map(); // tone file stem -> bundled URL, .mp3 preferred
  for (const [path, url] of Object.entries(audios || {})) {
    const base = baseName(path);
    if (!base || typeof url !== "string") continue;
    const ext = (String(path).match(/\.(mp3|ogg|wav)$/i) || [])[1];
    const rank = EXT_RANK[`.${(ext || "").toLowerCase()}`] ?? 99;
    const prev = byBase.get(base);
    if (!prev || rank < prev.rank) byBase.set(base, { url, rank });
  }

  let tones = BUILTIN_TONES;
  for (const mod of Object.values(manifests || {})) {
    const found = manifestTones(mod?.default);
    if (found.length > 0) { tones = found; break; }
  }

  return {
    tones,
    urlForTone: (tone) => {
      if (!tone?.file) return null;
      return byBase.get(baseName(tone.file))?.url || null;
    },
  };
}
