/**
 * The per-channel notification sound picker (its own component).
 *
 * Design (prototype): WhatsApp default = the FIHRIST default for WhatsApp,
 * Messenger default = the FIHRIST default for Messenger, and so on. The
 * tones are RECREATED with WebAudio in the same character/duration as each
 * channel's own sound — they are NOT copied from Meta's files (those belong
 * to Meta), and the screen says so.
 *
 * INTEGRATION SEAM (notifications team): there is no server field for sounds
 * yet — NotificationPreferencesOut carries channels/quiet_hours/workspace
 * only — so the choice is device-local today (localStorage
 * `fihrist:notif-sounds`, one tone id per group). When the team lands a
 * server field, replace `loadSoundChoices` / `saveSoundChoices` with the
 * server read/write and delete the localStorage path. The tone ids, the
 * group ids (`wa`/`ms`/`ig`/`shop`), the `onChoiceChange(group, toneId)`
 * contract and the `playTone` behaviour stay the same, so the team's work
 * merges into this file without touching the pages that render it.
 */
import React from "react";

export const SOUND_STORAGE_KEY = "fihrist:notif-sounds";

/** Recreated tones: [frequency Hz, start offset s, duration s, wave, volume].
 * Copied from the approved prototype's tone table (same notes, same
 * character) — these are our own oscillator notes, not Meta audio files. */
export const SOUND_TONES = Object.freeze({
  "wa-default": [[1318, 0, 0.1, "sine", 0.2], [1568, 0.1, 0.16, "sine", 0.2]],
  "wa-chime": [[1046, 0, 0.1, "triangle", 0.2], [1318, 0.09, 0.1, "triangle", 0.2], [1568, 0.18, 0.18, "triangle", 0.2]],
  "wa-soft": [[880, 0, 0.22, "sine", 0.14]],
  "ms-default": [[1175, 0, 0.09, "sine", 0.2], [880, 0.09, 0.16, "sine", 0.18]],
  "ms-pop": [[620, 0, 0.05, "square", 0.1], [1240, 0.05, 0.09, "sine", 0.16]],
  "ig-default": [[1568, 0, 0.08, "sine", 0.16], [2093, 0.08, 0.14, "sine", 0.14]],
  "ig-blip": [[1760, 0, 0.1, "triangle", 0.16]],
  "shop-bell": [[1568, 0, 0.3, "sine", 0.2], [2350, 0, 0.18, "sine", 0.06]],
  "shop-soft": [[784, 0, 0.14, "triangle", 0.16], [988, 0.13, 0.2, "triangle", 0.16]],
});

export const SOUND_GROUPS = Object.freeze([
  {
    id: "wa",
    labelAr: "صوت واتساب",
    labelEn: "WhatsApp sound",
    tones: [
      { id: "wa-default", labelAr: "نغمة واتساب الافتراضية", labelEn: "WhatsApp default tone", isDefault: true },
      { id: "wa-chime", labelAr: "جرس صاعد", labelEn: "Rising chime" },
      { id: "wa-soft", labelAr: "تنبيه هادئ", labelEn: "Soft alert" },
    ],
  },
  {
    id: "ms",
    labelAr: "صوت ماسنجر",
    labelEn: "Messenger sound",
    tones: [
      { id: "ms-default", labelAr: "نغمة ماسنجر الافتراضية", labelEn: "Messenger default tone", isDefault: true },
      { id: "ms-pop", labelAr: "نقرة سريعة", labelEn: "Quick pop" },
    ],
  },
  {
    id: "ig",
    labelAr: "صوت إنستغرام",
    labelEn: "Instagram sound",
    tones: [
      { id: "ig-default", labelAr: "نغمة إنستغرام الافتراضية", labelEn: "Instagram default tone", isDefault: true },
      { id: "ig-blip", labelAr: "ومضة قصيرة", labelEn: "Short blip" },
    ],
  },
  {
    id: "shop",
    labelAr: "صوت تنبيهات المحل",
    labelEn: "Shop alerts sound",
    helperAr: "نفاد مقاس، مرتجع كبير، ملخص اليوم.",
    helperEn: "Low stock, big return, end-of-day summary.",
    tones: [
      { id: "shop-bell", labelAr: "جرس المحل", labelEn: "Shop bell", isDefault: true },
      { id: "shop-soft", labelAr: "نغمة هادئة", labelEn: "Soft tone" },
    ],
  },
]);

export const SOUND_DEFAULTS = Object.freeze({
  wa: "wa-default",
  ms: "ms-default",
  ig: "ig-default",
  shop: "shop-bell",
});

/** The notes for a tone id; unknown ids fall back to the WhatsApp default
 * notes, never to silence. */
export function toneNotes(toneId) {
  return SOUND_TONES[toneId] || SOUND_TONES["wa-default"];
}

/** Read the device-local choices. Unknown or corrupt stored values fall back
 * to the group's default — a stored tone that no longer exists must not
 * silence the shop. */
export function loadSoundChoices(storage) {
  const out = { ...SOUND_DEFAULTS };
  if (!storage) return out;
  let parsed = null;
  try {
    parsed = JSON.parse(storage.getItem(SOUND_STORAGE_KEY) || "null");
  } catch {
    parsed = null;
  }
  if (!parsed || typeof parsed !== "object") return out;
  for (const group of SOUND_GROUPS) {
    const stored = parsed[group.id];
    if (typeof stored === "string" && group.tones.some((t) => t.id === stored)) {
      out[group.id] = stored;
    }
  }
  return out;
}

/** Persist the device-local choices. */
export function saveSoundChoices(storage, choices) {
  if (!storage) return;
  try {
    storage.setItem(SOUND_STORAGE_KEY, JSON.stringify(choices));
  } catch {
    // A device that refuses storage still plays tones; the choice just
    // does not survive a reload. Never a crash.
  }
}

let sharedAudioContext = null;

/** Play a tone through WebAudio. No-ops where the browser has no audio
 * (tests, silent devices) instead of throwing. */
export function playTone(toneId) {
  try {
    if (typeof window === "undefined") return false;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return false;
    if (!sharedAudioContext) sharedAudioContext = new Ctor();
    if (sharedAudioContext.state === "suspended") void sharedAudioContext.resume();
    const t0 = sharedAudioContext.currentTime;
    for (const [freq, offset, dur, wave, vol] of toneNotes(toneId)) {
      const osc = sharedAudioContext.createOscillator();
      const gain = sharedAudioContext.createGain();
      osc.type = wave;
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, t0 + offset);
      gain.gain.exponentialRampToValueAtTime(vol, t0 + offset + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + offset + dur);
      osc.connect(gain);
      gain.connect(sharedAudioContext.destination);
      osc.start(t0 + offset);
      osc.stop(t0 + offset + dur + 0.05);
    }
    return true;
  } catch {
    return false;
  }
}

/** The test-notification copy per channel (title + body, Arabic-first). */
export function testNotificationContent(channel) {
  if (channel === "ms") {
    return {
      title: "ماسنجر — رسالة جديدة",
      body: "عميل بيسأل: العباية السوداء متاحة مقاس L؟",
      titleEn: "Messenger — new message",
      bodyEn: "A customer asks: is the black abaya available in size L?",
    };
  }
  return {
    title: "واتساب — طلب جديد",
    body: "عميلة بتسأل عن فستان سهرة مقاس M — 450 ج.م",
    titleEn: "WhatsApp — new order",
    bodyEn: "A customer asks about an evening dress, size M — 450 EGP",
  };
}

export default function NotificationSoundPicker({ choices, onChoiceChange }) {
  const current = { ...SOUND_DEFAULTS, ...(choices || {}) };
  const [playing, setPlaying] = React.useState("");

  function choose(groupId, toneId) {
    const next = { ...current, [groupId]: toneId };
    saveSoundChoices(typeof window !== "undefined" ? window.localStorage : null, next);
    if (onChoiceChange) onChoiceChange(groupId, toneId);
    playTone(toneId);
  }

  function play(toneId) {
    playTone(toneId);
    setPlaying(toneId);
    window.setTimeout(() => setPlaying(""), 700);
  }

  return (
    <div>
      {SOUND_GROUPS.map((group) => (
        <div key={group.id} className="mb-3 last:mb-0">
          <div className="py-2 text-[13px] font-medium">
            {group.labelAr}
            {group.helperAr && (
              <span className="block text-[12px] font-normal text-muted-foreground">
                {group.helperAr}
              </span>
            )}
          </div>
          <div className="divide-y divide-border rounded-lg border border-border">
            {group.tones.map((tone) => (
              <label
                key={tone.id}
                className="flex cursor-pointer items-center gap-3 px-3 py-2.5 hover:bg-muted/40"
              >
                <input
                  type="radio"
                  name={`snd-${group.id}`}
                  value={tone.id}
                  checked={current[group.id] === tone.id}
                  onChange={() => choose(group.id, tone.id)}
                  data-testid={`sound-choice-${group.id}-${tone.id}`}
                  className="h-[19px] w-[19px] accent-primary"
                />
                <span className="flex-1 text-[13.5px]">{tone.labelAr}</span>
                {tone.isDefault && (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                    افتراضي
                  </span>
                )}
                <button
                  type="button"
                  aria-label={`تشغيل ${tone.labelAr}`}
                  data-testid={`sound-play-${tone.id}`}
                  onClick={(event) => {
                    event.preventDefault();
                    play(tone.id);
                  }}
                  className={`grid h-9 w-9 shrink-0 place-items-center rounded-full border border-border ${
                    playing === tone.id ? "bg-primary text-primary-foreground" : ""
                  }`}
                >
                  ▶
                </button>
              </label>
            ))}
          </div>
        </div>
      ))}
      <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-[12px] leading-relaxed text-amber-900">
        الأصوات دي معمولة بنفس نغمة ومدة وإحساس أصوات القنوات الحقيقية — مش منسوخة من
        ملفات ميتا الأصلية (دي ملكها)، والافتراضي هنا هو افتراضي كل قناة عندها.
      </p>
    </div>
  );
}
