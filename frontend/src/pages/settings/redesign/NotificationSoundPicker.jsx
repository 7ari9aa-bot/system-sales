/**
 * The per-channel notification sound picker (its own component).
 *
 * Wired to the real sounds now: the tones come from the shipped library
 * (`sounds.json` via `soundAssets.js` — FIHRIST's own synthesised files,
 * one per channel tone), and the choice lives on the SERVER
 * (`notifications.sound.*` registry keys, user scope). The parent reads the
 * keys through `useNotificationSounds` and passes them in as `choices`; a
 * tap previews the real file in place and reports the choice to the parent,
 * which saves the one key at once. There is no localStorage path any more:
 * the old device-local store (`fihrist:notif-sounds`) and the WebAudio
 * oscillator recreations are gone — the integration seam is closed. If the
 * server read fails, the parent passes nothing and each channel falls back
 * to its own default in memory, never to silence.
 *
 * The shared quiet chime is preview-only: it is the fallback for events
 * with no source channel, not a choice, so it has a play button and no
 * radio — same as the branch page's shared section.
 */
import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { loadSoundLibrary } from "@/lib/soundAssets";
import {
  SOUND_CHANNELS,
  playAudio,
  toneIdForChannel,
} from "@/lib/notificationSounds";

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
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const library = React.useMemo(() => loadSoundLibrary(), []);
  const [playing, setPlaying] = React.useState("");

  const tonesByChannel = React.useMemo(() => {
    const map = {};
    for (const channel of [...SOUND_CHANNELS, "shared"]) map[channel] = [];
    for (const tone of library.tones) {
      if (!map[tone.channel]) map[tone.channel] = [];
      map[tone.channel].push(tone);
    }
    return map;
  }, [library]);

  /** Preview one tone file. A preview is an explicit tap: it always plays,
   * even when the master switch is off — otherwise the choice could never
   * be heard. */
  function play(tone) {
    playAudio(library.urlForTone(tone));
    setPlaying(tone.id);
    if (typeof window !== "undefined") {
      window.setTimeout(() => setPlaying(""), 700);
    }
  }

  /** Tap a tone: hear it now, and make it the channel's tone. The parent
   * owns the server write; the picker reports the choice and writes nothing
   * itself. */
  function choose(channel, tone) {
    play(tone);
    if (onChoiceChange) onChoiceChange(channel, tone.id);
  }

  function toneName(tone) {
    return (isAr ? tone.name_ar : tone.name_en) || tone.id;
  }

  function playButton(tone) {
    return (
      <button
        type="button"
        aria-label={t("rd.notif.playTone", { name: toneName(tone) })}
        data-testid={`sound-play-${tone.id}`}
        onClick={(event) => {
          event.preventDefault();
          play(tone);
        }}
        className={`rs-play-btn ${playing === tone.id ? "playing" : ""}`}
      >
        ▶
      </button>
    );
  }

  return (
    <div>
      {SOUND_CHANNELS.map((channel) => {
        const tones = tonesByChannel[channel] || [];
        const current = toneIdForChannel(channel, choices, library.tones);
        const currentTone = tones.find((tone) => tone.id === current) || tones[0];
        return (
          <div key={channel} className="rs-row">
            <div className="rs-row-label">
              <span className="rs-row-label-text">{t(`notif.sound.channel.${channel}`)}</span>
            </div>
            <select
              aria-label={t(`notif.sound.channel.${channel}`)}
              data-testid={`sound-choice-${channel}`}
              value={current}
              onChange={(event) => {
                const tone = tones.find((item) => item.id === event.target.value);
                if (tone) choose(channel, tone);
              }}
              className="rs-inline-input"
              style={{ width: 180 }}
            >
              {tones.map((tone) => (
                <option key={tone.id} value={tone.id} data-testid={`sound-choice-${channel}-${tone.id}`}>
                  {toneName(tone)}{tone.default ? ` ★` : ""}
                </option>
              ))}
            </select>
            {currentTone ? playButton(currentTone) : null}
          </div>
        );
      })}
      {(tonesByChannel.shared || []).map((tone) => (
        <div key={tone.id} className="rs-row">
          <div className="rs-row-label">
            <span className="rs-row-label-text">{t("notif.sound.channel.shared")}</span>
            <span className="rs-row-helper">{t("notif.sound.shared.desc")}</span>
          </div>
          <span className="text-[13.5px] text-muted-foreground">{toneName(tone)}</span>
          {playButton(tone)}
        </div>
      ))}
      <p className="rs-card-foot">{t("rd.notif.sounds.note")}</p>
    </div>
  );
}
