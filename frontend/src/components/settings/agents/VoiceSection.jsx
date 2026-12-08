/** Voice: a named picker with a preview per voice, plus the plain-words settings.
 *
 *  The picker shows the curated shortlist first and the full provider set behind
 *  "show all" — 38 GPT-Live voices, never the ChatGPT-app names. Each voice gets
 *  one character line built from its own catalog fields (presentation + language /
 *  region), translated into the owner's language — the provider sends language
 *  and region in English, and the picker never shows raw English inside the
 *  Arabic UI. A preview button plays a short sample from
 *  POST /voice/voices/{id}/preview, with a loading state while the sample is
 *  being made so a tap always answers visibly.
 *
 *  Changing the voice applies to the NEXT call: a voice is immutable after a
 *  session starts, so a mid-call change would open a new session in the same
 *  thread instead. The page says that next to the picker, and while a call is
 *  live it says so again — the current call's voice does not change.
 *
 *  The choice is a per-agent draft: switching tabs keeps what was picked. When
 *  the agent's current voice is not in the list any more (removed from the
 *  catalog), the picker says so and offers the default instead of showing a
 *  list with nothing selected.
 *
 *  No voice here is Arabic-native — the dialect is carried by the personality
 *  instructions, not by the voice. The picker says so rather than implying an
 *  Egyptian voice exists.
 */

import React from "react";
import { Check, Loader2, Pause, Play, Volume2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import AgentSection, { Field, Segmented, ToggleRow } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import { shortlistFirst, voiceById, voiceDisplayName } from "@/voice/voiceCatalog";
import { useOptionalVoice } from "@/voice/VoiceProvider";
import {
  DEFAULT_VOICE_ID,
  VOICE_SPEEDS,
  fetchVoicePreviewUrl,
  normalizeVoiceSettings,
} from "@/lib/agentSettings";

/** Provider language/region names, in the owner's language. The catalog (and
 *  the server list) sends them in English; a value the dictionary does not
 *  know falls back to the provider's own name rather than vanishing. */
const LANGUAGE_KEYS = {
  English: "voice.language.english",
  Portuguese: "voice.language.portuguese",
  Spanish: "voice.language.spanish",
  German: "voice.language.german",
  French: "voice.language.french",
  Hindi: "voice.language.hindi",
  Japanese: "voice.language.japanese",
  Korean: "voice.language.korean",
};
const REGION_KEYS = {
  "North American": "voice.region.north_american",
  British: "voice.region.british",
  Australian: "voice.region.australian",
  Irish: "voice.region.irish",
  Filipino: "voice.region.filipino",
  "Southern U.S.": "voice.region.southern_us",
  Brazilian: "voice.region.brazilian",
  Argentine: "voice.region.argentine",
  Mexican: "voice.region.mexican",
};

export function characterLine(voice, t) {
  if (!voice) return "";
  const parts = [];
  if (voice.presentation === "feminine") parts.push(t("voice.presentation.feminine"));
  else if (voice.presentation === "masculine") parts.push(t("voice.presentation.masculine"));
  else if (voice.presentation === "neutral") parts.push(t("voice.presentation.neutral"));
  if (voice.language) {
    const key = LANGUAGE_KEYS[voice.language];
    parts.push(key ? t(key) : voice.language);
  }
  if (voice.region && voice.region !== "Neutral") {
    const key = REGION_KEYS[voice.region];
    parts.push(key ? t(key) : voice.region);
  }
  return parts.join(" · ");
}

/** What a voice's preview button shows: loading while the sample is being
 *  made (disabled, so a second tap cannot queue another fetch), pause while
 *  it plays, play otherwise. */
export function previewButtonState({ voiceId, playingId, loadingId }) {
  if (loadingId === voiceId) return { disabled: true, icon: "loading" };
  return { disabled: false, icon: playingId === voiceId ? "pause" : "play" };
}

export default function VoiceSection({ agent, voices, voicesFromServer, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const { lang } = useI18n();
  const { curated, rest } = shortlistFirst(voices);
  const [showAll, setShowAll] = React.useState(false);
  const [voiceId, setVoiceId, voiceDirty, markVoiceSaved] = useAgentDraft(agent?.id, () => agent?.voice_id || DEFAULT_VOICE_ID);
  const [settings, setSettings, settingsDirty, markSettingsSaved] = useAgentDraft(agent?.id, () =>
    normalizeVoiceSettings(agent?.voice_settings),
  );
  const dirty = voiceDirty || settingsDirty;

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "voice", dirty);
  }, [agent?.id, dirty, onDirtyChange]);
  const [playingId, setPlayingId] = React.useState(null);
  const [loadingId, setLoadingId] = React.useState(null);
  const [previewError, setPreviewError] = React.useState("");
  const audioRef = React.useRef(null);
  // A tap on a second voice while the first sample is still being made
  // invalidates the first fetch: only the latest tap may start audio, so a
  // slow sample can never play over the voice the owner actually picked.
  const loadTokenRef = React.useRef(0);
  const liveCall = useOptionalVoice()?.calling ?? false;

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
    loadTokenRef.current += 1;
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
    const token = ++loadTokenRef.current;
    setLoadingId(id);
    let url = null;
    try {
      url = await fetchVoicePreviewUrl(id);
    } catch {
      url = null;
    } finally {
      if (token === loadTokenRef.current) setLoadingId(null);
    }
    if (token !== loadTokenRef.current) {
      if (url && url.startsWith("blob:")) URL.revokeObjectURL(url);
      return;
    }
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

  const save = async () => {
    const result = await onSave({ voice_id: voiceId, voice_settings: settings });
    if (!result?.unstored?.length) {
      markVoiceSaved(voiceId);
      markSettingsSaved(settings);
    }
    return result;
  };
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
  // The agent's saved voice is gone from the list (removed from the catalog):
  // say so and offer the default, instead of a list with nothing selected.
  // While the list itself is still loading there is nothing to compare against.
  const unknownVoice =
    Boolean(agent?.voice_id) && voices.length > 0 && !voiceById(voices, agent.voice_id);

  return (
    <AgentSection
      id="agent-voice"
      draftKey={`${voiceId}|${JSON.stringify(settings)}`}
      testId="agent-voice"
      title={t("agentSettings.sections.voice")}
      desc={t("agentSettings.voice.desc")}
      onSave={save}
      saveDisabled={!canSave}
      dirty={dirty}
    >
      <p className="text-[12.5px] leading-6 text-muted-foreground">{t("agentSettings.voice.noArabicVoice")}</p>
      {!voicesFromServer ? (
        <p className="rounded-lg bg-warning/10 px-3 py-2 text-[12.5px] text-warning">
          {t("agentSettings.voice.fromCatalog")}
        </p>
      ) : null}
      {unknownVoice ? (
        <p
          data-testid="voice-unknown"
          role="alert"
          className="flex flex-wrap items-center gap-2 rounded-lg bg-warning/10 px-3 py-2 text-[12.5px] leading-6 text-warning"
        >
          <span>{t("agentSettings.voice.unknownVoice")}</span>
          <button
            type="button"
            onClick={() => setVoiceId(DEFAULT_VOICE_ID)}
            className="font-medium text-primary hover:underline"
          >
            {t("agentSettings.voice.useDefault")}
          </button>
        </p>
      ) : null}
      <Field label={t("agentSettings.voice.picker")}>
        {voices.length === 0 ? (
          <p data-testid="voice-loading" role="status" className="py-2 text-[12.5px] text-muted-foreground">
            {t("agentSettings.voice.loading")}
          </p>
        ) : (
          <>
            <ul data-testid="voice-picker" className="grid gap-2 sm:grid-cols-2">
              {visible.map((voice) => {
                const selected = voice.id === voiceId;
                const button = previewButtonState({ voiceId: voice.id, playingId, loadingId });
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
                      disabled={button.disabled}
                      aria-busy={button.disabled}
                      aria-label={t("agentSettings.voice.preview").replace("{name}", voiceDisplayName(voice, lang))}
                      title={t("agentSettings.voice.preview").replace("{name}", voiceDisplayName(voice, lang))}
                      className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary/10 text-primary hover:bg-primary/20 disabled:opacity-50"
                    >
                      {button.icon === "loading" ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : button.icon === "pause" ? (
                        <Pause className="h-4 w-4" />
                      ) : (
                        <Play className="h-4 w-4" />
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => setVoiceId(voice.id)}
                      aria-pressed={selected}
                      className="min-w-0 flex-1 text-start"
                    >
                      <span className="flex items-center gap-1.5 text-[13.5px] font-medium">
                        {voiceDisplayName(voice, lang)}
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
          </>
        )}
        <p className="mt-2 text-[12px] text-muted-foreground">{t("agentSettings.voice.changeApplies")}</p>
        {liveCall ? (
          <p data-testid="voice-live-call-note" className="mt-1 text-[12px] leading-6 text-muted-foreground">
            {t("agentSettings.voice.liveCallNote")}
          </p>
        ) : null}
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
