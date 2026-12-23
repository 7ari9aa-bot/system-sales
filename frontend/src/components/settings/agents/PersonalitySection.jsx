/** Personality: one object, shared by voice and text. Tone preset + characteristic
 *  toggles + free-text instructions + nickname + answer length — the ChatGPT
 *  Personalization shape; the tone list is the backend validator's own enum
 *  (backend/app/modules/ai/personality.py), so the two cannot drift apart.
 *
 *  Voice choice is sound, not personality: nothing here creates a second persona
 *  for voice. But the section DOES show which form the assistant speaks in:
 *  the chosen voice's presentation (feminine/masculine, from GET /voice/voices)
 *  decides whether the voice instructions use feminine or masculine agreement —
 *  a female voice must speak as a female. The note below the heading states it,
 *  with the examples, so the owner sees the link between the voice they picked
 *  and the form the assistant speaks in.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field, Segmented } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import {
  ANSWER_LENGTHS,
  CHARACTER_LEVELS,
  PERSONALITY_MAX_CHARS,
  TONE_PRESETS,
  normalizePersonality,
} from "@/lib/agentSettings";

export default function PersonalitySection({ agent, voice, voicesLoaded = true, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const [personality, setPersonality, dirty, markSaved] = useAgentDraft(agent?.id, () =>
    normalizePersonality(agent?.personality),
  );

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "personality", dirty);
  }, [agent?.id, dirty, onDirtyChange]);

  const set = (patch) => setPersonality((cur) => ({ ...cur, ...patch }));
  const instructions = personality.custom_instructions ?? "";
  const over = instructions.length - PERSONALITY_MAX_CHARS;

  const save = async () => {
    const result = await onSave({
      personality: { ...personality, custom_instructions: instructions.slice(0, PERSONALITY_MAX_CHARS) },
    });
    if (!result?.unstored?.length) markSaved(personality);
    return result;
  };

  // The form the assistant speaks in follows the chosen voice, never a guess:
  // the voice's presentation comes from GET /voice/voices. A voice with no
  // presentation in the catalog gets the "unknown" line, not an invented form.
  // The note is always there once the voice list has loaded — when the voice
  // itself is missing (an id the catalog no longer carries) it says so instead
  // of vanishing, and while the list is still loading it says nothing rather
  // than flashing the wrong form for a frame.
  const voiceGenderKey =
    voice?.presentation === "feminine"
      ? "feminine"
      : voice?.presentation === "masculine"
        ? "masculine"
        : voice?.presentation === "neutral"
          ? "neutral"
          : "unknown";

  return (
    <AgentSection
      id="agent-personality"
      draftKey={JSON.stringify(personality)}
      testId="agent-personality"
      title={t("agentSettings.sections.personality")}
      desc={t("agentSettings.personality.desc")}
      onSave={save}
      saveDisabled={!canSave || over > 0}
      dirty={dirty}
    >
      {voicesLoaded && voice ? (
        <p data-testid="personality-voice-gender" className="rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
          {t(`agentSettings.personality.voiceGender.${voiceGenderKey}`).replace("{name}", voice.label)}
        </p>
      ) : voicesLoaded && agent?.voice_id ? (
        <p data-testid="personality-voice-gender" className="rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.personality.voiceGender.unknown").replace("{name}", agent.voice_id)}
        </p>
      ) : null}
      <Field label={t("agentSettings.personality.tone")}>
        <Segmented
          ariaLabel={t("agentSettings.personality.tone")}
          value={personality.tone_preset}
          onChange={(tone_preset) => set({ tone_preset })}
          options={TONE_PRESETS.map((value) => ({
            value,
            label: t(`agentSettings.personality.tone.${value}`),
          }))}
        />
      </Field>
      {[
        ["warmth", "agentSettings.personality.warmth"],
        ["enthusiasm", "agentSettings.personality.enthusiasm"],
        ["emoji", "agentSettings.personality.emoji"],
      ].map(([key, labelKey]) => (
        <Field key={key} label={t(labelKey)}>
          <Segmented
            ariaLabel={t(labelKey)}
            value={personality[key]}
            onChange={(next) => set({ [key]: next })}
            options={CHARACTER_LEVELS.map((value) => ({
              value,
              label: t(`agentSettings.personality.level.${value}`),
            }))}
          />
        </Field>
      ))}
      <Field label={t("agentSettings.personality.answerLength")}>
        <Segmented
          ariaLabel={t("agentSettings.personality.answerLength")}
          value={personality.answer_length}
          onChange={(answer_length) => set({ answer_length })}
          options={ANSWER_LENGTHS.map((value) => ({
            value,
            label: t(`agentSettings.personality.length.${value}`),
          }))}
        />
      </Field>
      <Field label={t("agentSettings.personality.nickname")} hint={t("agentSettings.personality.nicknameHint")} htmlFor="agent-nickname">
        <input
          id="agent-nickname"
          type="text"
          value={personality.nickname}
          onChange={(e) => set({ nickname: e.target.value })}
          maxLength={80}
          className="w-full max-w-md rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
        />
      </Field>
      <Field label={t("agentSettings.personality.instructions")} hint={t("agentSettings.personality.instructionsHint")} htmlFor="agent-instructions">
        <textarea
          id="agent-instructions"
          value={instructions}
          onChange={(e) => set({ custom_instructions: e.target.value })}
          rows={5}
          className="w-full resize-y rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] leading-6 outline-none focus:border-primary/40"
        />
        <p className={`mt-1 text-[11.5px] ${over > 0 ? "text-destructive" : "text-muted-foreground"}`}>
          {over > 0
            ? t("agentSettings.personality.over").replace("{n}", String(over))
            : t("agentSettings.personality.left").replace("{n}", String(PERSONALITY_MAX_CHARS - instructions.length))}
        </p>
      </Field>
    </AgentSection>
  );
}
