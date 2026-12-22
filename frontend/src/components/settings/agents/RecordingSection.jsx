/** Transcript retention (G9): how long the spoken words are kept.
 *
 *  ``voice.transcript_retention_days`` — how long a web voice session's
 *  transcript is kept before the daily ``voice.transcript_purge`` job deletes
 *  it. 0 means keep forever. Audio is not retained at all (transcripts-only
 *  retention, the decided policy), and web voice sessions are never
 *  audio-recorded — their words land in the conversation as messages.
 *
 *  (The phone-call recording mode that used to sit here was removed with the
 *  recorded-dead inbound-call layer: no phone line exists to record, and a
 *  switch nothing reads would pretend otherwise.)
 *
 *  Tenant-level, not per-agent: both tabs see the same block, and it saves through
 *  the settings API (POST /settings/bulk), not the agent PATCH — so it is not gated
 *  by the agent page's canSave flag. Dirtiness is reported under the stable
 *  "voice-recording" key, not an agent id, so a tab switch cannot strand it.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";
import { useSettings } from "@/components/settings/useSettings";

export const TRANSCRIPT_RETENTION_KEY = "voice.transcript_retention_days";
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
