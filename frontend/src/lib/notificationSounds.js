/**
 * Notification sounds — the pure half.
 *
 * The library is small on purpose (Slack's pattern: a small built-in library,
 * one default per scope, tap-to-preview, server-stored choice). Each channel
 * has its own tones and its own default; events with no source channel use the
 * one shared quiet chime. Nothing here touches the network or the DOM, so it
 * is tested with no browser: the hook (`useNotificationSounds`) owns the
 * settings read, the manifest, and the Audio element.
 *
 * The registry keys are the contract with the backend worker — these exact
 * names, registered with user scope so the choice is the person's, not the
 * store's. The defaults are the channels' own defaults (WhatsApp's Bubble,
 * Messenger's ding, Instagram's ping).
 */

/** Registry keys for the sound preferences — exact names, do not rename. */
export const SOUND_KEYS = Object.freeze({
  whatsapp: "notifications.sound.whatsapp",
  messenger: "notifications.sound.messenger",
  instagram: "notifications.sound.instagram",
  enabled: "notifications.sound.enabled",
  repeatUrgent: "notifications.sound.repeat_urgent",
});

/** The channels' own defaults — each channel's default is FIHRIST's default for it. */
export const SOUND_DEFAULTS = Object.freeze({
  whatsapp: "whatsapp-bubble",
  messenger: "messenger-ding",
  instagram: "instagram-ping",
  enabled: true,
  repeatUrgent: false,
});

export const SOUND_CHANNELS = Object.freeze(["whatsapp", "messenger", "instagram"]);
export const SHARED_TONE_ID = "shared-quiet-chime";

/** Urgent kinds: a new order, low stock, a return requested. */
export const URGENT_KINDS = Object.freeze([
  "order_received",
  "low_stock",
  "return_requested",
  // The POS return producer writes kind "return" today; the return-requested
  // producer the backend worker adds uses "return_requested". Both repeat.
  "return",
]);

/** Urgent repeats: every 60s, at most 5 times, then silence even if unread. */
export const REPEAT_INTERVAL_MS = 60_000;
export const REPEAT_MAX = 5;

/**
 * The eleven tones from the channel-sounds research (§7): each channel's
 * signature default plus its most recognisable alternates, plus one shared
 * quiet chime. This table is the FALLBACK — the shipped `sounds.json`
 * manifest (see `soundAssets.js`) is the truth when it exists, and this
 * table is what the picker and the bell use until the sound files land.
 * The `file` names are the fixed contract with the sound worker.
 */
export const BUILTIN_TONES = Object.freeze([
  { id: "whatsapp-bubble", channel: "whatsapp", name_ar: "فقاعة", name_en: "Bubble", default: true, file: "whatsapp-bubble.mp3", duration_s: 0.2, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'The Best Bubble Pop Sound For Game and UI' by el_boss, https://freesound.org/people/el_boss/sounds/669918 (preview https://cdn.freesound.org/previews/669/669918_9129912-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "whatsapp-note", channel: "whatsapp", name_ar: "نغمة", name_en: "Note", default: false, file: "whatsapp-note.mp3", duration_s: 0.52, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Opening/Pop-up.wav' by GabrielAraujo, https://freesound.org/people/GabrielAraujo/sounds/242605 (preview https://cdn.freesound.org/previews/242/242605_4414128-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "whatsapp-tritone-cousin", channel: "whatsapp", name_ar: "ثلاث نغمات", name_en: "Tri-tone cousin", default: false, file: "whatsapp-tritone-cousin.mp3", duration_s: 0.9, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'jingle1' by soneproject, https://freesound.org/people/soneproject/sounds/255100 (preview https://cdn.freesound.org/previews/255/255100_2127539-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "whatsapp-rebound", channel: "whatsapp", name_ar: "ارتداد", name_en: "Rebound", default: false, file: "whatsapp-rebound.mp3", duration_s: 0.8, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'boing 2.wav' by AuDRoger, https://freesound.org/people/AuDRoger/sounds/471152 (preview https://cdn.freesound.org/previews/471/471152_9938764-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -24 dBFS, peak cap -8 dBFS), mono 44.1kHz" },
  { id: "whatsapp-popcorn", channel: "whatsapp", name_ar: "فرقعة", name_en: "Popcorn", default: false, file: "whatsapp-popcorn.mp3", duration_s: 0.4, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Pop (made by DuffyBro)' by DuffyBro, https://freesound.org/people/DuffyBro/sounds/319107 (preview https://cdn.freesound.org/previews/319/319107_5422458-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "whatsapp-chord", channel: "whatsapp", name_ar: "وتر", name_en: "Chord", default: false, file: "whatsapp-chord.mp3", duration_s: 0.9, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Chime' by schreibsel, https://freesound.org/people/schreibsel/sounds/539915 (preview https://cdn.freesound.org/previews/539/539915_7898982-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "messenger-ding", channel: "messenger", name_ar: "رنة", name_en: "Ding", default: true, file: "messenger-ding.mp3", duration_s: 0.7, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'ding.wav' by Daphne_in_Wonderland, https://freesound.org/people/Daphne_in_Wonderland/sounds/127149 (preview https://cdn.freesound.org/previews/127/127149_667113-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "messenger-soft-ding", channel: "messenger", name_ar: "رنة هادئة", name_en: "Soft ding", default: false, file: "messenger-soft-ding.mp3", duration_s: 0.466, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Soft-Notifications - Bell - LowDing.mp3' by LegitCheese, https://freesound.org/people/LegitCheese/sounds/571511 (preview https://cdn.freesound.org/previews/571/571511_2226836-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -24 dBFS, peak cap -8 dBFS), mono 44.1kHz" },
  { id: "instagram-ping", channel: "instagram", name_ar: "رنين", name_en: "Ping", default: true, file: "instagram-ping.mp3", duration_s: 0.144, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Supershort Ping, Or Short Notification.wav' by LilMati, https://freesound.org/people/MATRIXXX_/sounds/495650 (preview https://cdn.freesound.org/previews/495/495650_6142149-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -18 dBFS, peak cap -2 dBFS), mono 44.1kHz" },
  { id: "instagram-soft-pop", channel: "instagram", name_ar: "نقرة هادئة", name_en: "Soft pop", default: false, file: "instagram-soft-pop.mp3", duration_s: 0.086, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'UI Series: Hollow pop' by brandondelehoy, https://freesound.org/people/brandondelehoy/sounds/333428 (preview https://cdn.freesound.org/previews/333/333428_4682121-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -24 dBFS, peak cap -8 dBFS), mono 44.1kHz" },
  { id: "shared-quiet-chime", channel: "shared", name_ar: "رنين هادئ", name_en: "Quiet chime", default: false, file: "shared-quiet-chime.mp3", duration_s: 0.319, licence: "CC0 1.0 Universal (public domain dedication)", source: "Openverse/Freesound: 'Chime Notification' by Jofae, https://freesound.org/people/Jofae/sounds/380482 (preview https://cdn.freesound.org/previews/380/380482_6512973-hq.mp3); trimmed to <1s, silence-trimmed, fade in/out, loudness-matched (RMS target -26 dBFS, peak cap -10 dBFS), mono 44.1kHz" },
]);

/**
 * Which channel a notification came from.
 *
 * The row's `channel` is the DELIVERY channel (inapp/email/push), not the
 * source — the source lives in the payload, where the producer that knows
 * the event puts it (`payload.channel`, `payload.source_channel`, or
 * `payload.platform`). A row with no source channel gets the shared chime.
 */
export function channelOfNotification(notification) {
  if (!notification || typeof notification !== "object") return null;
  const payload = notification.payload && typeof notification.payload === "object"
    ? notification.payload
    : {};
  for (const field of ["channel", "source_channel", "platform"]) {
    if (SOUND_CHANNELS.includes(payload[field])) return payload[field];
  }
  if (SOUND_CHANNELS.includes(notification.channel)) return notification.channel;
  return null;
}

/** The tone id a channel resolves to under these preferences (or its default). */
export function toneIdForChannel(channel, prefs, tones) {
  const list = Array.isArray(tones) ? tones : [];
  const saved = prefs?.[channel];
  if (typeof saved === "string" && saved && list.some((t) => t.id === saved && t.channel === channel)) {
    return saved;
  }
  const marked = list.find((t) => t.channel === channel && t.default);
  if (marked) return marked.id;
  return SOUND_DEFAULTS[channel] || null;
}

/** The tone object to play for a notification, or null when the library is empty. */
export function resolveTone(notification, prefs, tones) {
  const list = Array.isArray(tones) ? tones : [];
  if (list.length === 0) return null;
  const channel = channelOfNotification(notification);
  if (channel) {
    const id = toneIdForChannel(channel, prefs, list);
    return list.find((t) => t.id === id) || list.find((t) => t.channel === channel) || null;
  }
  return list.find((t) => t.id === SHARED_TONE_ID) || null;
}

function toBool(value, fallback) {
  if (value === undefined || value === null || value === "") return fallback;
  if (typeof value === "boolean") return value;
  if (typeof value === "string") return value.toLowerCase() === "true";
  return Boolean(value);
}

/** The five sound preferences out of a settings values dict, defaults filled in. */
export function prefsFromValues(values) {
  const v = values && typeof values === "object" ? values : {};
  return {
    whatsapp: typeof v[SOUND_KEYS.whatsapp] === "string" && v[SOUND_KEYS.whatsapp]
      ? v[SOUND_KEYS.whatsapp]
      : SOUND_DEFAULTS.whatsapp,
    messenger: typeof v[SOUND_KEYS.messenger] === "string" && v[SOUND_KEYS.messenger]
      ? v[SOUND_KEYS.messenger]
      : SOUND_DEFAULTS.messenger,
    instagram: typeof v[SOUND_KEYS.instagram] === "string" && v[SOUND_KEYS.instagram]
      ? v[SOUND_KEYS.instagram]
      : SOUND_DEFAULTS.instagram,
    enabled: toBool(v[SOUND_KEYS.enabled], SOUND_DEFAULTS.enabled),
    repeatUrgent: toBool(v[SOUND_KEYS.repeatUrgent], SOUND_DEFAULTS.repeatUrgent),
  };
}

/**
 * Whether "HH:MM"–"HH:MM" covers `now`. Overnight windows (22:00–07:00) wrap
 * past midnight; a missing end means quiet hours are off, not all-day.
 */
export function inQuietHours(start, end, now = new Date()) {
  if (!start || !end) return false;
  const toMinutes = (hhmm) => {
    const [h, m] = String(hhmm).split(":").map((n) => parseInt(n, 10));
    if (Number.isNaN(h) || Number.isNaN(m)) return null;
    return h * 60 + m;
  };
  const from = toMinutes(start);
  const to = toMinutes(end);
  if (from == null || to == null) return false;
  const at = now.getHours() * 60 + now.getMinutes();
  if (from === to) return false;
  if (from < to) return at >= from && at < to;
  return at >= from || at < to; // overnight
}

/** Sound plays only when the master switch is on and it is not quiet hours. */
export function shouldPlaySound({ enabled, quietNow }) {
  return Boolean(enabled) && !quietNow;
}

/**
 * Play one tone file. Returns true when a play was attempted; false when there
 * is nothing to play with. A browser that refuses (no user gesture yet) fails
 * async — that rejection is swallowed, never thrown, so a blocked sound can
 * never break the bell.
 */
export function playAudio(url, { AudioCtor } = {}) {
  const Ctor = AudioCtor || globalThis.Audio;
  if (!url || typeof Ctor !== "function") return false;
  try {
    const audio = new Ctor(url);
    const result = audio.play?.();
    if (result && typeof result.catch === "function") result.catch(() => {});
    return true;
  } catch {
    return false;
  }
}

/**
 * The rows in `next` that the bell had never seen and are still unread — the
 * ones that arrived while the screen was open. The first load is never new:
 * old rows must not toast. Never throws on a missing list.
 */
export function diffNewNotifications(prev, next) {
  const rows = Array.isArray(next) ? next : [];
  if (!Array.isArray(prev)) return [];
  const seen = new Map(prev.map((n) => [n?.id, n]));
  return rows.filter((n) => {
    if (!n || n.read_at != null) return false;
    const before = seen.get(n.id);
    if (!before) return true;
    // An aggregated new-message row keeps its id while its count grows:
    // message 2..n in the same conversation is a new arrival and must
    // toast/ring again, not hide behind the first message's announcement.
    const countBefore = Number(before.payload?.count) || 1;
    const countNow = Number(n.payload?.count) || 1;
    return countNow > countBefore;
  });
}

/**
 * Replays an urgent notification's sound on a bounded schedule until the
 * caller stops it (read/acknowledged) or the bound is reached. The timer and
 * the play are passed in, so it is tested with no browser. `play` is called
 * on every repeat — it re-checks enabled/quiet itself, so a repeat that
 * lands inside quiet hours stays silent without cancelling the schedule.
 */
export function createUrgentRepeater({
  play,
  setTimer,
  clearTimer,
  intervalMs = REPEAT_INTERVAL_MS,
  maxRepeats = REPEAT_MAX,
}) {
  const pending = new Map(); // id -> { timer, played }

  function arm(id, entry) {
    entry.timer = setTimer(() => {
      entry.played += 1;
      try { play(id); } catch { /* a failed replay never stops the schedule */ }
      if (entry.played >= maxRepeats) {
        pending.delete(id);
      } else {
        arm(id, entry);
      }
    }, intervalMs);
  }

  return {
    start(id) {
      if (!id || pending.has(id)) return;
      const entry = { timer: null, played: 0 };
      pending.set(id, entry);
      arm(id, entry);
    },
    stop(id) {
      const entry = pending.get(id);
      if (!entry) return;
      if (entry.timer) clearTimer(entry.timer);
      pending.delete(id);
    },
    stopAll() {
      for (const entry of pending.values()) {
        if (entry.timer) clearTimer(entry.timer);
      }
      pending.clear();
    },
    pendingCount() {
      return pending.size;
    },
  };
}
