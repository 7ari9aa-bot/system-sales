/** Voice: a named picker with a preview per voice, plus the plain-words settings.
 *
 *  The picker shows the curated shortlist first and the full provider set behind
 *  "show all" — 38 GPT-Live voices, never the ChatGPT-app names. Each voice gets
 *  one character line built from its own catalog fields (presentation + language /
 *  region), and a preview button that plays a short sample from
 *  POST /voice/voices/{id}/preview.
 *
 *  Changing the voice applies to the NEXT call: a voice is immutable after a
 *  session starts, so a mid-call change would open a new session in the same
 *  thread instead. The page says that next to the picker.
 *
 *  No voice here is Arabic-native — the dialect is carried by the personality
 *  instructions, not by the voice. The picker says so rather than implying an
 *  Egyptian voice exists.
 */

import React from "react";
import { Check, Pause, Play, Volume2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field, Segmented, ToggleRow } from "./AgentSection";
import { shortlistFirst, voiceById } from "@/voice/voiceCatalog";
import {
  DEFAULT_VOICE_ID,
  VOICE_SPEEDS,
  fetchVoicePreviewUrl,
  normalizeVoiceSettings,
} from "@/lib/agentSettings";

function characterLine(voice, t) {
  if (!voice) return "";
  const parts = [];
  if (voice.presentation === "feminine") parts.push(t("voice.presentation.feminine"));
  else if (voice.presentation === "masculine") parts.push(t("voice.presentation.masculine"));
  else if (voice.presentation === "neutral") parts.push(t("voice.presentation.neutral"));
  if (voice.language) parts.push(voice.language);
  if (voice.region && voice.region !== "Neutral") parts.push(voice.region);
  return parts.join(" · ");
}

export default function VoiceSection({ agent, voices, voicesFromServer, canSave, onSave }) {
  const t = useT();
  const { curated, rest } = shortlistFirst(voices);
  const [showAll, setShowAll] = React.useState(false);
  const [voiceId, setVoiceId] = React.useState(agent?.voice_id || DEFAULT_VOICE_ID);
  const [settings, setSettings] = React.useState(() => normalizeVoiceSettings(agent?.voice_settings));
  const [playingId, setPlayingId] = React.useState(null);
  const [previewError, setPreviewError] = React.useState("");
  const audioRef = React.useRef(null);

  React.useEffect(() => {
    setVoiceId(agent?.voice_id || DEFAULT_VOICE_ID);
    setSettings(normalizeVoiceSettings(agent?.voice_settings));
  }, [agent?.id]);

  React.useEffect(
    () => () => {
      try {
        audioRef.current?.pause?.();
      } catch {
        /* the sample is already gone */
      }
    },
    [],
  );

  const stopPreview = () => {
    try {
      audioRef.current?.pause?.();
    } catch {
      /* already stopped */
    }
    audioRef.current = null;
    setPlayingId(null);
  };

  const preview = async (id) => {
    if (playingId === id) {
      stopPreview();
      return;
    }
    stopPreview();
    setPreviewError("");
    const url = await fetchVoicePreviewUrl(id);
    if (!url) {
      setPreviewError(t("agentSettings.voice.previewUnavailable"));
      return;
    }
    const audio = new Audio(url);
    audioRef.current = audio;
    audio.onended = () => {
      setPlayingId(null);
      if (url.startsWith("blob:")) URL.revokeObjectURL(url);
    };
    audio.onerror = () => {
      setPlayingId(null);
      setPreviewError(t("agentSettings.voice.previewUnavailable"));
    };
    setPlayingId(id);
    try {
      await audio.play();
    } catch {
      setPlayingId(null);
      setPreviewError(t("agentSettings.voice.previewUnavailable"));
    }
  };

  const save = () => onSave({ voice_id: voiceId, voice_settings: settings });
  const visible = showAll ? [...curated, ...rest] : curated;
  // The form the assistant speaks in follows the voice being picked, live as
  // the owner taps: feminine voice → feminine agreement, masculine → masculine.
  // The presentation comes from GET /voice/voices; a voice with none in the
  // catalog gets the "unknown" line, never an invented gender.
  const selectedVoice = voiceById(voices, voiceId);
  const speaksAsKey =
    selectedVoice?.presentation === "feminine"
      ? "feminine"
      : selectedVoice?.presentation === "masculine"
        ? "masculine"
        : selectedVoice?.presentation === "neutral"
          ? "neutral"
          : "unknown";

  return (
    <AgentSection
      testId="agent-voice"
      title={t("agentSettings.sections.voice")}
      desc={t("agentSettings.voice.desc")}
      onSave={save}
      saveDisabled={!canSave}
    >
      <p className="text-[12.5px] leading-6 text-muted-foreground">{t("agentSettings.voice.noArabicVoice")}</p>
      {!voicesFromServer ? (
        <p className="rounded-lg bg-warning/10 px-3 py-2 text-[12.5px] text-warning">
          {t("agentSettings.voice.fromCatalog")}
        </p>
      ) : null}
      <Field label={t("agentSettings.voice.picker")}>
        <ul data-testid="voice-picker" className="grid gap-2 sm:grid-cols-2">
          {visible.map((voice) => {
            const selected = voice.id === voiceId;
            const playing = playingId === voice.id;
            return (
              <li
                key={voice.id}
                data-testid={`voice-option-${voice.id}`}
                data-selected={selected ? "true" : "false"}
                className={`flex items-center gap-2.5 rounded-xl border px-3 py-2.5 ${
                  selected ? "border-primary bg-primary/5" : "border-border bg-surface/40"
                }`}
              >
                <button
                  type="button"
                  onClick={() => preview(voice.id)}
                  aria-label={t("agentSettings.voice.preview").replace("{name}", voice.label)}
                  title={t("agentSettings.voice.preview").replace("{name}", voice.label)}
                  className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary/10 text-primary hover:bg-primary/20"
                >
                  {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                </button>
                <button
                  type="button"
                  onClick={() => setVoiceId(voice.id)}
                  aria-pressed={selected}
                  className="min-w-0 flex-1 text-start"
                >
                  <span className="flex items-center gap-1.5 text-[13.5px] font-medium">
                    {voice.label}
                    {selected ? <Check className="h-4 w-4 shrink-0 text-primary" /> : null}
                  </span>
                  <span className="block truncate text-[11.5px] text-muted-foreground">
                    {characterLine(voice, t)}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        {rest.length > 0 ? (
          <button
            type="button"
            data-testid="voice-show-all"
            onClick={() => setShowAll((v) => !v)}
            className="mt-2 text-[12.5px] font-medium text-primary hover:underline"
          >
            {showAll
              ? t("agentSettings.voice.showLess")
              : t("agentSettings.voice.showAll").replace("{n}", String(rest.length))}
          </button>
        ) : null}
        {previewError ? (
          <p role="alert" className="mt-2 flex items-center gap-1.5 text-[12px] text-destructive">
            <Volume2 className="h-3.5 w-3.5" />
            {previewError}
          </p>
        ) : null}
        <p className="mt-2 text-[12px] text-muted-foreground">{t("agentSettings.voice.changeApplies")}</p>
        <p data-testid="voice-gender-note" className="mt-1 text-[12px] leading-6 text-muted-foreground">
          {t(`agentSettings.voice.speaksAs.${speaksAsKey}`)}
        </p>
      </Field>
      <Field label={t("agentSettings.voice.speed")}>
        <Segmented
          ariaLabel={t("agentSettings.voice.speed")}
          value={settings.speed}
          onChange={(speed) => setSettings((cur) => ({ ...cur, speed }))}
          options={VOICE_SPEEDS.map((value) => ({
            value,
            label: t(`agentSettings.voice.speed.${value}`),
          }))}
        />
      </Field>
      <ToggleRow
        label={t("agentSettings.voice.autoPlay")}
        hint={t("agentSettings.voice.autoPlayHint")}
        checked={settings.auto_play}
        onChange={(auto_play) => setSettings((cur) => ({ ...cur, auto_play }))}
      />
      <ToggleRow
        label={t("agentSettings.voice.background")}
        hint={t("agentSettings.voice.backgroundHint")}
        checked={settings.background}
        onChange={(background) => setSettings((cur) => ({ ...cur, background }))}
      />
      <ToggleRow
        label={t("agentSettings.voice.allowInterruptions")}
        hint={t("agentSettings.voice.allowInterruptionsHint")}
        checked={settings.allow_interruptions}
        onChange={(allow_interruptions) => setSettings((cur) => ({ ...cur, allow_interruptions }))}
      />
    </AgentSection>
  );
}
