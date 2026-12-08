/** Recording & retention (G9): whether phone calls are recorded, and how long the
 *  spoken words are kept.
 *
 *  Two separate keys for two separate decisions (the Figma pattern: AI availability
 *  vs content-training are separate keys, and changing one never changes the other):
 *
 *  * ``voice.recording_mode`` — off (default) / with_notice / with_consent. The mode
 *    is the shop's policy for INBOUND PHONE calls; a number provisioned with its own
 *    non-off mode keeps it. Web voice sessions are never audio-recorded by this key —
 *    their words land in the conversation as messages.
 *  * ``voice.transcript_retention_days`` — how long those spoken words are kept before
 *    the daily ``voice.transcript_purge`` job deletes them. 0 means keep forever.
 *    Audio is not retained at all (transcripts-only retention, the decided policy).
 *
 *  The control must make what each mode does unmistakable, including the two honest
 *  limits: the consent mode records NOTHING today (no consent-capture path exists on
 *  the call yet), and no inbound phone line is provisioned yet, so the policy is
 *  stored now and governs calls once a line exists. A switch that pretended
 *  otherwise would be the defect this section exists to prevent.
 *
 *  Tenant-level, not per-agent: both tabs see the same block, and it saves through
 *  the settings API (POST /settings/bulk), not the agent PATCH — so it is not gated
 *  by the agent page's canSave flag. Dirtiness is reported under the stable
 *  "voice-recording" key, not an agent id, so a tab switch cannot strand it.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field, Segmented } from "./AgentSection";
import { useSettings } from "@/components/settings/useSettings";

export const RECORDING_MODE_KEY = "voice.recording_mode";
export const TRANSCRIPT_RETENTION_KEY = "voice.transcript_retention_days";
export const RECORDING_MODES = ["off", "with_notice", "with_consent"];
export const RETENTION_MIN_DAYS = 0;
export const RETENTION_MAX_DAYS = 365;

/** Clamp the retention window to what the server accepts (0–365); an empty or
 *  non-numeric input is 0 — keep forever — never a silent deletion window. */
export function coerceRetentionDays(value) {
  if (value === "" || value === null || value === undefined) return 0;
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.min(RETENTION_MAX_DAYS, Math.max(RETENTION_MIN_DAYS, Math.trunc(n)));
}

export default function RecordingSection({ onDirtyChange }) {
  const t = useT();
  const s = useSettings({ domain: "voice" });
  const mode = s.values[RECORDING_MODE_KEY] ?? "off";
  const days = s.values[TRANSCRIPT_RETENTION_KEY] ?? 30;

  React.useEffect(() => {
    onDirtyChange?.("voice-recording", "recording", s.dirty);
  }, [s.dirty, onDirtyChange]);

  const save = async () => {
    const outcome = await s.save();
    return { unstored: outcome.failed ?? [] };
  };

  return (
    <AgentSection
      id="agent-recording"
      draftKey={JSON.stringify(s.values)}
      testId="agent-recording"
      title={t("agentSettings.sections.recording")}
      desc={t("agentSettings.recording.desc")}
      onSave={save}
      saveDisabled={s.loading || Boolean(s.error)}
      dirty={s.dirty}
    >
      {s.loading ? (
        <p role="status" className="py-2 text-[13px] text-muted-foreground">
          {t("agentSettings.recording.loading")}
        </p>
      ) : s.error ? (
        <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-[12.5px] leading-6 text-destructive">
          {t("agentSettings.recording.loadError")}
        </p>
      ) : (
        <>
          <Field
            label={t("agentSettings.recording.mode")}
            hint={t("agentSettings.recording.modeHint")}
            htmlFor="agent-recording-mode"
          >
            <div id="agent-recording-mode">
              <Segmented
                value={mode}
                ariaLabel={t("agentSettings.recording.mode")}
                options={RECORDING_MODES.map((value) => ({
                  value,
                  label: t(`agentSettings.recording.mode.${value}`),
                }))}
                onChange={(value) => s.setValue(RECORDING_MODE_KEY, value)}
              />
            </div>
            {/* One box, always visible, saying exactly what the CHOSEN mode does —
                the mode must be unmistakable, not a label the owner has to guess. */}
            <p
              data-testid="agent-recording-mode-explainer"
              className="mt-2 rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground"
            >
              {t(`agentSettings.recording.explains.${mode}`)}
            </p>
          </Field>
          <Field
            label={t("agentSettings.recording.retention")}
            hint={t("agentSettings.recording.retentionHint")}
            htmlFor="agent-recording-retention"
          >
            <span className="flex items-center gap-2">
              <input
                id="agent-recording-retention"
                type="number"
                min={RETENTION_MIN_DAYS}
                max={RETENTION_MAX_DAYS}
                value={days}
                onChange={(e) =>
                  s.setValue(TRANSCRIPT_RETENTION_KEY, coerceRetentionDays(e.target.value))
                }
                className="w-24 rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
              />
              <span className="text-[13px] text-muted-foreground">
                {t("agentSettings.recording.days")}
              </span>
            </span>
          </Field>
          <p className="rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
            {t("agentSettings.recording.scopeNote")}
          </p>
          <p className="rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
            {t("agentSettings.recording.noLineNote")}
          </p>
        </>
      )}
    </AgentSection>
  );
}
