/**
 * The per-channel notification sound picker (its own component).
 *
 * The tones are FIHRIST's eleven, synthesised live with Web Audio
 * (`notificationToneSynth.js`) — no audio files, one loudness for all.
 * The choice lives on the SERVER (`notifications.sound.*` registry keys,
 * user scope): the parent reads the keys through `useNotificationSounds`
 * and passes them in as `choices`; a tap previews the tone in place and
 * reports the choice to the parent, which saves the one key at once.
 * There is no localStorage path. If the server read fails, the parent
 * passes nothing and each channel falls back to its own default in
 * memory, never to silence.
 *
 * The shared quiet chime is preview-only: it is the fallback for events
 * with no source channel, not a choice, so it has a play button and no
 * radio.
 */
import React from "react";
import { Play } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { DsSelect, IconButton } from "@/components/ds";
import "@/components/ds/ds.css";
import { previewSynthTone } from "@/lib/notificationToneSynth";
import {
  BUILTIN_TONES,
  SOUND_CHANNELS,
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
  const [playing, setPlaying] = React.useState("");

  const tonesByChannel = React.useMemo(() => {
    const map = {};
    for (const channel of [...SOUND_CHANNELS, "shared"]) map[channel] = [];
    for (const tone of BUILTIN_TONES) {
      if (!map[tone.channel]) map[tone.channel] = [];
      map[tone.channel].push(tone);
    }
    return map;
  }, []);

  /** Preview one tone. A preview is an explicit tap: it always plays,
   * even when the master switch is off — otherwise the choice could never
   * be heard. */
  function play(tone) {
    previewSynthTone(tone.id);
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
      <IconButton
        label={t("rd.notif.playTone", { name: toneName(tone) })}
        variant={playing === tone.id ? "primary" : "secondary"}
        aria-pressed={playing === tone.id}
        data-testid={`sound-play-${tone.id}`}
        onClick={(event) => {
          event.preventDefault();
          play(tone);
        }}
      >
        {/* Media play glyphs do not mirror in RTL. */}
        <Play size={16} aria-hidden="true" />
      </IconButton>
    );
  }

  return (
    <div>
      {SOUND_CHANNELS.map((channel) => {
        const tones = tonesByChannel[channel] || [];
        const current = toneIdForChannel(channel, choices, BUILTIN_TONES);
        const currentTone = tones.find((tone) => tone.id === current) || tones[0];
        return (
          <div key={channel} className="rs-row">
            <div className="rs-row-label">
              <span className="rs-row-label-text">{t(`notif.sound.channel.${channel}`)}</span>
            </div>
            <DsSelect
              aria-label={t(`notif.sound.channel.${channel}`)}
              data-testid={`sound-choice-${channel}`}
              value={current}
              onChange={(event) => {
                const tone = tones.find((item) => item.id === event.target.value);
                if (tone) choose(channel, tone);
              }}
              className="w-[180px] max-w-full"
            >
              {tones.map((tone) => (
                <option key={tone.id} value={tone.id} data-testid={`sound-choice-${channel}-${tone.id}`}>
                  {toneName(tone)}{tone.default ? ` ★` : ""}
                </option>
              ))}
            </DsSelect>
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
          <span className="text-sm text-muted-foreground">{toneName(tone)}</span>
          {playButton(tone)}
        </div>
      ))}
      <p className="rs-card-foot">{t("rd.notif.sounds.note")}</p>
    </div>
  );
}
