/** The analytics agent's four settings, in the one agent section.
 *
 *  They used to live on the AI console (`/settings/ai/analytics-agent`, the
 *  Center's registry page for the `analytics_agent` domain): the same
 *  assistant, edited in a second place, under a different name, with a
 *  different save. The Center address now links here (manifest `links`), so
 *  this section is the one editor for all four keys.
 *
 *  What each key controls (registry `analytics_agent.*`, all tenant scope,
 *  saved through the same POST /settings/bulk the Center used):
 *    - `enabled` — the master switch: off, and the assistant answers no
 *      business question at all (GitHub's "who can use it" is one switch,
 *      not a switch per question);
 *    - `default_period` — the report window the assistant assumes when the
 *      owner asks without one (7d/30d/90d/ytd/all);
 *    - `min_confidence` — the recommendation threshold: at or above it the
 *      assistant presents a recommendation, below it only a suggestion
 *      (the audit's documented steps are 0.5/0.7/0.8/0.9);
 *    - `include_branches` — which branches' data the assistant may analyse,
 *      as named branches, not pasted ids (the Center's generic list field
 *      showed raw UUIDs); empty means all branches, and the control says so.
 *
 *  The section reads its labels and descriptions from the registry
 *  definitions, so a registry wording change lands here without a frontend
 *  edit — only the period labels and the branch list are local.
 */

import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { useSettings } from "@/components/settings/useSettings";
import { loadScopeOptions } from "@/components/settings/scopeOptions";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import AgentSection, { Field, Segmented, ToggleRow } from "./AgentSection";

export const ANALYTICS_KEYS = Object.freeze({
  enabled: "analytics_agent.enabled",
  defaultPeriod: "analytics_agent.default_period",
  minConfidence: "analytics_agent.min_confidence",
  includeBranches: "analytics_agent.include_branches",
});

/** The documented confidence steps. A stored value outside the steps is
 *  still offered as its own option, so the control never pretends the
 *  stored value is one of the steps. Pure, so the options are testable
 *  without a browser. */
export function confidenceOptions(value) {
  const steps = [0.5, 0.7, 0.8, 0.9];
  // Stored floats come back as float32 artefacts (0.699999988079071 for
  // 0.7): round to the documented precision so the value matches its step
  // instead of adding a duplicate raw-float option.
  const current = typeof value === "number" ? Math.round(value * 100) / 100 : null;
  const all = current !== null && !steps.includes(current) ? [...steps, current].sort((a, b) => a - b) : steps;
  return all.map((step) => ({ value: step, label: `${Math.round(step * 100)}%` }));
}

/** Toggle one branch id in the included list. Pure, so the multi-select is
 *  testable without a browser. */
export function toggleBranch(list, id) {
  const current = Array.isArray(list) ? list : [];
  return current.includes(id) ? current.filter((item) => item !== id) : [...current, id];
}

/** Map a useSettings save outcome onto the AgentSection contract: a key the
 *  server refused to store is reported as unstored, never as saved. Pure. */
export function analyticsSaveResult(outcome) {
  if (outcome?.failed?.length) return { unstored: outcome.failed };
  return { unstored: [] };
}

const PERIOD_OPTIONS = ["7d", "30d", "90d", "ytd", "all"];

export default function AnalyticsAgentSection({ onDirtyChange }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const s = useSettings({ domain: "analytics_agent" });
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;

  const [branches, setBranches] = React.useState(null);
  const [branchesError, setBranchesError] = React.useState("");
  React.useEffect(() => {
    let alive = true;
    loadScopeOptions("branch")
      .then((rows) => {
        if (alive) setBranches(rows);
      })
      .catch(() => {
        if (alive) setBranchesError(t("agentSettings.analytics.branchesLoadError"));
      });
    return () => {
      alive = false;
    };
  }, [t]);

  // The page guards the tab from closing while anything is unsaved: this
  // section is not per-agent, so it reports under its own id.
  React.useEffect(() => {
    onDirtyChange?.("analytics-agent", "analytics", s.dirty);
  }, [s.dirty, onDirtyChange]);

  const defLabel = (key) => {
    const def = s.defMap?.[key];
    if (!def) return key;
    return (isAr ? def.label_ar : def.label_en) || key;
  };
  const defDesc = (key) => {
    const def = s.defMap?.[key];
    if (!def) return "";
    return (isAr ? def.description_ar : def.description_en) || "";
  };

  const save = async () => {
    const outcome = await s.save();
    return analyticsSaveResult(outcome);
  };

  const enabled = s.values[ANALYTICS_KEYS.enabled] ?? true;
  const period = s.values[ANALYTICS_KEYS.defaultPeriod] ?? "30d";
  const rawConfidence = s.values[ANALYTICS_KEYS.minConfidence] ?? 0.7;
  const confidence = typeof rawConfidence === "number" ? Math.round(rawConfidence * 100) / 100 : rawConfidence;
  const included = Array.isArray(s.values[ANALYTICS_KEYS.includeBranches])
    ? s.values[ANALYTICS_KEYS.includeBranches]
    : [];
  const knownIds = new Set((branches ?? []).map((row) => row.id));
  const unknownIds = included.filter((id) => branches !== null && !knownIds.has(id));

  return (
    <AgentSection
      title={t("agentSettings.analytics.title")}
      desc={t("agentSettings.analytics.desc")}
      onSave={save}
      saveDisabled={!mayWrite || s.loading}
      dirty={s.dirty}
      id="analytics-agent"
      draftKey={JSON.stringify(s.values)}
      testId="analytics-agent-section"
    >
      {s.loading ? (
        <p role="status" className="text-[13px] text-muted-foreground">
          {t("settings.agents.loading")}
        </p>
      ) : (
        <fieldset disabled={!mayWrite} className="grid gap-4 sm:grid-cols-2">
          <ToggleRow
            label={defLabel(ANALYTICS_KEYS.enabled)}
            hint={defDesc(ANALYTICS_KEYS.enabled)}
            checked={Boolean(enabled)}
            onChange={(checked) => s.setValue(ANALYTICS_KEYS.enabled, checked)}
          />
          <Field label={defLabel(ANALYTICS_KEYS.defaultPeriod)} hint={defDesc(ANALYTICS_KEYS.defaultPeriod)}>
            <Segmented
              value={period}
              ariaLabel={defLabel(ANALYTICS_KEYS.defaultPeriod)}
              options={PERIOD_OPTIONS.map((value) => ({
                value,
                label: t(`settings.enum.analytics_agent.default_period.${value}`, value),
              }))}
              onChange={(value) => s.setValue(ANALYTICS_KEYS.defaultPeriod, value)}
            />
          </Field>
          <Field label={defLabel(ANALYTICS_KEYS.minConfidence)} hint={defDesc(ANALYTICS_KEYS.minConfidence)}>
            <Segmented
              value={confidence}
              ariaLabel={defLabel(ANALYTICS_KEYS.minConfidence)}
              options={confidenceOptions(confidence)}
              onChange={(value) => s.setValue(ANALYTICS_KEYS.minConfidence, value)}
            />
          </Field>
          <Field label={defLabel(ANALYTICS_KEYS.includeBranches)} hint={defDesc(ANALYTICS_KEYS.includeBranches)}>
            {branches === null && !branchesError ? (
              <p role="status" className="text-[12.5px] text-muted-foreground">
                {t("settings.agents.loading")}
              </p>
            ) : (
              <div className="flex flex-wrap gap-1.5" role="group" aria-label={defLabel(ANALYTICS_KEYS.includeBranches)}>
                <button
                  type="button"
                  aria-pressed={included.length === 0}
                  onClick={() => s.setValue(ANALYTICS_KEYS.includeBranches, [])}
                  className={`min-h-11 rounded-[var(--ds-radius-md)] border px-3 py-1.5 text-[12.5px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)] active:bg-[var(--ds-selected)] ${
                    included.length === 0
                      ? "border-[var(--ds-action)] bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]"
                      : "border-[var(--ds-line-strong)] bg-[var(--ds-surface)] text-[var(--ds-ink-muted)] hover:bg-[var(--ds-surface-subtle)] hover:text-[var(--ds-ink)]"
                  }`}
                >
                  {t("agentSettings.analytics.branchesAll")}
                </button>
                {(branches ?? []).map((row) => {
                  const selected = included.includes(row.id);
                  return (
                    <button
                      key={row.id}
                      type="button"
                      aria-pressed={selected}
                      title={row.hint || undefined}
                      onClick={() => s.setValue(ANALYTICS_KEYS.includeBranches, toggleBranch(included, row.id))}
                      className={`min-h-11 rounded-[var(--ds-radius-md)] border px-3 py-1.5 text-[12.5px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)] active:bg-[var(--ds-selected)] ${
                        selected
                          ? "border-[var(--ds-action)] bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]"
                          : "border-[var(--ds-line-strong)] bg-[var(--ds-surface)] text-[var(--ds-ink-muted)] hover:bg-[var(--ds-surface-subtle)] hover:text-[var(--ds-ink)]"
                      }`}
                    >
                      {row.name}
                    </button>
                  );
                })}
                {unknownIds.map((id) => (
                  <span
                    key={id}
                    title={t("agentSettings.analytics.branchesUnknown")}
                    className="rounded-lg border border-dashed border-[var(--ds-line)] px-3 py-1.5 text-[12.5px] text-muted-foreground"
                  >
                    {id}
                  </span>
                ))}
              </div>
            )}
            {branchesError ? (
              <p role="alert" className="mt-2 text-[12px] text-[var(--ds-warning)]">
                {branchesError}
              </p>
            ) : null}
          </Field>
        </fieldset>
      )}
      {s.conflict ? (
        <p role="alert" className="text-[12.5px] text-[var(--ds-danger)]">
          {s.conflict.message}
        </p>
      ) : null}
      {!mayWrite ? (
        <p className="text-[12.5px] text-muted-foreground">{t("settings.access.readOnly")}</p>
      ) : null}
    </AgentSection>
  );
}
