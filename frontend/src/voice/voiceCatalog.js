/** The GPT-Live voice catalog the picker offers.
 *
 *  The list mirrors the provider's published GPT-Live voices: the 29 already in
 *  `backend/app/modules/voice/application/voice_profile.py` plus the 9 the diagnosis
 *  verified against OpenAI's GPT-Live 1.1 list (alloy, ash, ballad, cedar, coral,
 *  echo, sage, shimmer, verse) — 38 in total. ChatGPT-app names (Arbor, Breeze, …)
 *  are NOT API voices and are never listed here.
 *
 *  This is a FALLBACK: the picker first asks GET /voice/voices and uses the server
 *  list when it answers. The fallback exists so the picker still works before that
 *  endpoint lands, and because the gateway — not this file — is the final authority
 *  on which voices open a session.
 *
 *  Character lines are derived from the catalog's own fields (presentation +
 *  language/region), never invented personality copy: no voice here is Arabic-native,
 *  and the picker says so rather than implying an Egyptian voice exists.
 *
 *  Presentation is three-valued, mirroring the backend enum
 *  (backend/app/modules/voice/application/voice_profile.py): "feminine" |
 *  "masculine" | "neutral". Neutral is a documented value, not a missing one —
 *  the provider documents those voices as usable either way, or documents
 *  nothing and the sources conflict — so the picker says "neutral" and the
 *  assistant speaks in the default form, instead of guessing a gender.
 */

export const DEFAULT_VOICE_ID = "marin";

/** Curated shortlist, shown first: the documented default plus the voices OpenAI's
 *  own GPT-Live guide names, then a few more. "Show all" reveals the rest. */
export const CURATED_VOICE_IDS = [
  "marin",
  "pearl",
  "quartz",
  "ripple",
  "halo",
  "vesper",
  "gleam",
  "willow",
];

export const VOICE_CATALOG = [
  { id: "marin", label: "Marin", labelAr: "مارين", language: "English", region: "Neutral", presentation: "feminine" },
  { id: "gleam", label: "Gleam", labelAr: "غليم", language: "English", region: "North American", presentation: "feminine" },
  { id: "meridian", label: "Meridian", labelAr: "ميريديان", language: "English", region: "North American", presentation: "masculine" },
  { id: "halo", label: "Halo", labelAr: "هالو", language: "English", region: "British", presentation: "feminine" },
  { id: "vesper", label: "Vesper", labelAr: "فيسبر", language: "English", region: "British", presentation: "masculine" },
  { id: "pearl", label: "Pearl", labelAr: "بيرل", language: "English", region: "Australian", presentation: "feminine" },
  { id: "quartz", label: "Quartz", labelAr: "كوارتز", language: "English", region: "Australian", presentation: "feminine" },
  { id: "ripple", label: "Ripple", labelAr: "ريبل", language: "English", region: "Australian", presentation: "masculine" },
  { id: "willow", label: "Willow", labelAr: "ويلو", language: "English", region: "Irish", presentation: "feminine" },
  { id: "stone", label: "Stone", labelAr: "ستون", language: "English", region: "Irish", presentation: "masculine" },
  { id: "beacon", label: "Beacon", labelAr: "بيكون", language: "English", region: "Filipino", presentation: "masculine" },
  { id: "delta", label: "Delta", labelAr: "دلتا", language: "English", region: "Southern U.S.", presentation: "feminine" },
  { id: "cinder", label: "Cinder", labelAr: "سيندر", language: "English", region: "Southern U.S.", presentation: "masculine" },
  { id: "bossa", label: "Bossa", labelAr: "بوسا", language: "Portuguese", region: "Brazilian", presentation: "feminine" },
  { id: "tempo", label: "Tempo", labelAr: "تيمبو", language: "Portuguese", region: "Brazilian", presentation: "masculine" },
  { id: "calandria", label: "Calandria", labelAr: "كالاندريا", language: "Spanish", region: "Argentine", presentation: "feminine" },
  { id: "compas", label: "Compás", labelAr: "كومباس", language: "Spanish", region: "Argentine", presentation: "masculine" },
  { id: "hornero", label: "Hornero", labelAr: "أورنيرو", language: "Spanish", region: "Argentine", presentation: "masculine" },
  { id: "luciernaga", label: "Luciérnaga", labelAr: "لوسييرناغا", language: "Spanish", region: "Mexican", presentation: "feminine" },
  { id: "destello", label: "Destello", labelAr: "ديستييو", language: "Spanish", region: "Mexican", presentation: "masculine" },
  { id: "nuri", label: "Nuri", labelAr: "نوري", language: "German", region: "Neutral", presentation: "feminine" },
  { id: "juni", label: "Juni", labelAr: "يوني", language: "German", region: "Neutral", presentation: "feminine" },
  { id: "flitz", label: "Flitz", labelAr: "فليتس", language: "German", region: "Neutral", presentation: "masculine" },
  { id: "brise", label: "Brise", labelAr: "بريز", language: "French", region: "Neutral", presentation: "feminine" },
  { id: "sillage", label: "Sillage", labelAr: "سياج", language: "French", region: "Neutral", presentation: "masculine" },
  { id: "nira", label: "Nira", labelAr: "نيرا", language: "Hindi", region: "Neutral", presentation: "feminine" },
  { id: "harema", label: "Harema", labelAr: "هاريما", language: "Japanese", region: "Neutral", presentation: "feminine" },
  { id: "shida", label: "Shida", labelAr: "شيدا", language: "Japanese", region: "Neutral", presentation: "masculine" },
  { id: "noeul", label: "Noeul", labelAr: "نويول", language: "Korean", region: "Neutral", presentation: "feminine" },
  // The 9 GPT-Live voices the in-code catalog was missing (diagnosis §1.2).
  // Presentation verified by the backend 2026-12-05 against the provider's own
  // docs: echo masculine and shimmer feminine (OpenAI's older TTS character
  // table), coral feminine and cedar masculine (secondary sources, uncontested),
  // alloy/ash/ballad/sage/verse neutral (documented as usable either way, or
  // the sources conflict — guessing a binary would be the live bug again).
  { id: "alloy", label: "Alloy", labelAr: "ألوي", language: "English", region: "Neutral", presentation: "neutral" },
  { id: "ash", label: "Ash", labelAr: "آش", language: "English", region: "Neutral", presentation: "neutral" },
  { id: "ballad", label: "Ballad", labelAr: "بالاد", language: "English", region: "Neutral", presentation: "neutral" },
  { id: "cedar", label: "Cedar", labelAr: "سيدار", language: "English", region: "Neutral", presentation: "masculine" },
  { id: "coral", label: "Coral", labelAr: "كورال", language: "English", region: "Neutral", presentation: "feminine" },
  { id: "echo", label: "Echo", labelAr: "إيكو", language: "English", region: "Neutral", presentation: "masculine" },
  { id: "sage", label: "Sage", labelAr: "سيج", language: "English", region: "Neutral", presentation: "neutral" },
  { id: "shimmer", label: "Shimmer", labelAr: "شيمر", language: "English", region: "Neutral", presentation: "feminine" },
  { id: "verse", label: "Verse", labelAr: "فيرس", language: "English", region: "Neutral", presentation: "neutral" },
];

export function voiceById(voices, id) {
  return (Array.isArray(voices) ? voices : []).find((v) => v?.id === id) ?? null;
}

/** Curated shortlist first (in curated order), then the rest in catalog order.
 *  A voice the server returns that is not in the shortlist still appears — the
 *  shortlist is an ordering, never a filter. */
export function shortlistFirst(voices) {
  const list = Array.isArray(voices) ? [...voices] : [];
  const curated = [];
  for (const id of CURATED_VOICE_IDS) {
    const found = list.find((v) => v?.id === id);
    if (found) curated.push(found);
  }
  const rest = list.filter((v) => !CURATED_VOICE_IDS.includes(v?.id));
  return { curated, rest, all: [...curated, ...rest] };
}

/** Normalise one server row (GET /voice/voices) to the shape the picker reads. */
export function normalizeVoice(row) {
  if (!row || typeof row !== "object") return null;
  const id = typeof row.id === "string" ? row.id.trim() : "";
  if (!id) return null;
  return {
    id,
    label: typeof row.label === "string" && row.label.trim() ? row.label.trim() : id,
    labelAr:
      typeof row.labelAr === "string" && row.labelAr.trim()
        ? row.labelAr.trim()
        : typeof row.label_ar === "string" && row.label_ar.trim()
          ? row.label_ar.trim()
          : (VOICE_CATALOG.find((v) => v.id === id)?.labelAr ?? ""),
    language: typeof row.language === "string" ? row.language : "",
    region: typeof row.region === "string" ? row.region : "",
    presentation:
      row.presentation === "feminine" || row.presentation === "masculine" || row.presentation === "neutral"
        ? row.presentation
        : null,
  };
}

/** The name the picker shows: in Arabic, the transliteration first with the
 *  provider's own name beside it — the names are proper names, so they are
 *  transliterated, never translated, and no Arabic-native voice is implied
 *  (the picker already says none exists). English shows the label alone. */
export function voiceDisplayName(voice, lang) {
  if (!voice) return "";
  if (lang === "ar" && voice.labelAr) return `${voice.labelAr} (${voice.label})`;
  return voice.label ?? voice.id ?? "";
}
