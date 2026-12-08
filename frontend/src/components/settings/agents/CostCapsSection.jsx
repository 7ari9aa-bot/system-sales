/** Cost caps & usage: the owner-facing AI budget controls (G8).
 *
 *  Tenant-wide, not per-agent — the caps live on the tenant (who pays) while
 *  the spend breakdown is per agent (who uses). One block, dense by design:
 *  the spend meter, the cap fields, the per-agent spend, and the model
 *  gating live together instead of spread across empty cards.
 *
 *  Billing-gated, like the billing section: the two GETs need `billing:read`
 *  (owner + billing manager). A member without it sees a locked note, not
 *  the numbers — money figures are not shown to roles that may not act on
 *  them. The save needs `billing:write` and writes both the policy and the
 *  model allow-list, then re-reads both and reports anything unstored.
 *
 *  Model gating (Notion pattern): enabling it with no explicit choice seeds
 *  the CHEAP aliases only — the expensive ones (strong = the sales
 *  assistant's reasoning model, omni = the voice model) stay OFF until the
 *  owner opts in, and the toggle names that consequence.
 */

import React from "react";
import { Link } from "react-router-dom";
import { TriangleAlert } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import AgentSection, { Field, Segmented, ToggleRow } from "./AgentSection";

const ON_EXCEED_MODES = ["block", "warn", "fallback"];

// The server sends money as fixed-point decimal strings (ADR-053). Editable
// cap fields keep the raw string; DISPLAYED spend is rounded for the owner
// (a per-agent cost of $0.00017200 is precision nobody can act on).
function money(value) {
  if (value === null || value === undefined || value === "") return "0";
  return String(value);
}

export function formatAgentCost(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n === 0) return "0";
  if (Math.abs(n) < 0.01) return "<0.01";
  return n.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Percent for display, locale-formatted (Intl) with Latin digits to
 *  match the rest of the settings numbers. Interpolating "{n}%" into an
 *  Arabic sentence rendered "%0" — the weak % sign reorders in RTL. */
export function formatCostPercent(ratio, lang) {
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(
    (Number(ratio) || 0) / 100,
  );
}

/** A money amount as one bidi-isolated LTR unit: "$<0.01" inside Arabic
 *  text otherwise renders garbled ("0.01>$"). */
function Money({ value, className }) {
  return (
    <span dir="ltr" className={className}>
      ${formatAgentCost(value)}
    </span>
  );
}

const DEFAULT_COST_NAMES = {
  "Sales Intelligence Agent": "settings.agents.storeAssistant",
  "Customer Service Agent": "settings.agents.replyAgent",
};

function toNumber(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

export async function loadBudgetPolicy(apiFn = api) {
  return apiFn("/ai/budget/policy");
}

export async function loadModelGating(apiFn = api) {
  return apiFn("/ai/budget/models");
}

export default function CostCapsSection({ agent, onDirtyChange, initialPolicy = null, initialModels = null, initialForbidden = false }) {
  const t = useT();
  const { lang } = useI18n();
  const [policy, setPolicy] = React.useState(initialPolicy);
  const [models, setModels] = React.useState(initialModels);
  const [loadError, setLoadError] = React.useState("");
  const [forbidden, setForbidden] = React.useState(initialForbidden);

  // Drafts, seeded from the last-saved server rows. Initialised from the
  // initial props when present (so a static render already shows the saved
  // values) and re-seeded by effect when the rows arrive from the fetch.
  const [hardCap, setHardCap] = React.useState(initialPolicy ? money(initialPolicy.hard_cap) : "");
  const [softCap, setSoftCap] = React.useState(
    initialPolicy && initialPolicy.soft_cap !== null && initialPolicy.soft_cap !== undefined
      ? money(initialPolicy.soft_cap)
      : "",
  );
  const [warnThreshold, setWarnThreshold] = React.useState(
    initialPolicy ? String(initialPolicy.warning_threshold ?? 80) : "",
  );
  const [onExceed, setOnExceed] = React.useState(initialPolicy?.on_exceed ?? "block");
  const [gatingEnabled, setGatingEnabled] = React.useState(Boolean(initialModels?.gating_enabled));
  const [allowedAliases, setAllowedAliases] = React.useState(
    initialModels ? (initialModels.models ?? []).filter((m) => m.allowed).map((m) => m.alias) : [],
  );
  const [seeded, setSeeded] = React.useState(Boolean(initialPolicy && initialModels));

  const load = React.useCallback(async () => {
    setLoadError("");
    setForbidden(false);
    try {
      const [policyRow, modelsRow] = await Promise.all([loadBudgetPolicy(), loadModelGating()]);
      setPolicy(policyRow);
      setModels(modelsRow);
    } catch (err) {
      if (err?.status === 403) setForbidden(true);
      else setLoadError(err?.message || "");
    }
  }, []);

  React.useEffect(() => {
    if (initialPolicy && initialModels) return;
    load();
  }, [initialPolicy, initialModels, load]);

  const seedDrafts = React.useCallback((policyRow, modelsRow) => {
    if (!policyRow || !modelsRow) return;
    setHardCap(money(policyRow.hard_cap));
    setSoftCap(policyRow.soft_cap === null || policyRow.soft_cap === undefined ? "" : money(policyRow.soft_cap));
    setWarnThreshold(String(policyRow.warning_threshold ?? 80));
    setOnExceed(policyRow.on_exceed ?? "block");
    setGatingEnabled(Boolean(modelsRow.gating_enabled));
    setAllowedAliases((modelsRow.models ?? []).filter((m) => m.allowed).map((m) => m.alias));
    setSeeded(true);
  }, []);

  React.useEffect(() => {
    if (!seeded) seedDrafts(policy, models);
  }, [policy, models, seeded, seedDrafts]);

  const dirty =
    seeded &&
    policy &&
    models &&
    (hardCap !== money(policy.hard_cap) ||
      softCap !== (policy.soft_cap === null || policy.soft_cap === undefined ? "" : money(policy.soft_cap)) ||
      warnThreshold !== String(policy.warning_threshold ?? 80) ||
      onExceed !== (policy.on_exceed ?? "block") ||
      gatingEnabled !== Boolean(models.gating_enabled) ||
      JSON.stringify([...allowedAliases].sort()) !==
        JSON.stringify((models.models ?? []).filter((m) => m.allowed).map((m) => m.alias).sort()));

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "costs", Boolean(dirty));
  }, [agent?.id, dirty, onDirtyChange]);

  const save = async () => {
    const policyBody = {
      hard_cap: hardCap.trim(),
      soft_cap: softCap.trim() === "" ? null : softCap.trim(),
      warning_threshold: toNumber(warnThreshold, 80),
      on_exceed: onExceed,
    };
    const modelsBody = { gating_enabled: gatingEnabled, allowed_aliases: allowedAliases };
    const [freshPolicy, freshModels] = await Promise.all([
      api("/ai/budget/policy", { method: "PUT", body: policyBody }),
      api("/ai/budget/models", { method: "PUT", body: modelsBody }),
    ]);
    setPolicy(freshPolicy);
    setModels(freshModels);
    setSeeded(false);
    seedDrafts(freshPolicy, freshModels);
    const unstored = [];
    if (money(freshPolicy.hard_cap) !== hardCap.trim()) unstored.push("hard_cap");
    if ((freshPolicy.soft_cap === null ? "" : money(freshPolicy.soft_cap)) !== (softCap.trim() === "" ? "" : softCap.trim())) unstored.push("soft_cap");
    if (String(freshPolicy.warning_threshold) !== String(toNumber(warnThreshold, 80))) unstored.push("warning_threshold");
    if (freshPolicy.on_exceed !== onExceed) unstored.push("on_exceed");
    if (Boolean(freshModels.gating_enabled) !== gatingEnabled) unstored.push("gating_enabled");
    return { unstored };
  };

  const toggleAlias = (alias, checked) => {
    setAllowedAliases((cur) => (checked ? [...cur, alias] : cur.filter((a) => a !== alias)));
  };

  const ratio = policy ? toNumber(policy.ratio_percent, 0) : 0;
  const overCap = ratio >= 100;

  return (
    <AgentSection
      id="agent-costs"
      draftKey={JSON.stringify([hardCap,softCap,warnThreshold,onExceed,gatingEnabled,allowedAliases])}
      testId="agent-cost-caps"
      title={t("agentSettings.sections.costs")}
      desc={t("agentSettings.costs.desc")}
      onSave={save}
      saveDisabled={forbidden || !policy || !models || !(Number(hardCap) > 0) || (softCap.trim() !== "" && !(Number(softCap) > 0))}
      dirty={Boolean(dirty)}
    >
      {forbidden ? (
        <p data-testid="agent-cost-caps-locked" className="flex items-start gap-2 rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {t("agentSettings.costs.locked")}
        </p>
      ) : loadError ? (
        <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive">
          {t("agentSettings.costs.loadError")}
          <button type="button" onClick={load} className="ms-3 underline">
            {t("common.retry", "Retry")}
          </button>
        </p>
      ) : !policy || !models ? (
        <p role="status" className="py-2 text-[13px] text-muted-foreground">{t("agentSettings.costs.loading")}</p>
      ) : (
        <>
          {policy.hard_stopped ? (
            <p data-testid="agent-cost-caps-stopped" role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-[12.5px] leading-6 text-destructive">
              {t("agentSettings.costs.stopped")}
            </p>
          ) : null}
          {/* Spend meter: this month against the cap, in one line. */}
          <div>
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-[13px]">
              <span dir="ltr" className="font-medium">
                ${formatAgentCost(policy.month_spend)}{" "}
                <span className="text-muted-foreground">/ ${formatAgentCost(policy.hard_cap)}</span>
              </span>
              <span className="text-[12px] text-muted-foreground">
                {t("agentSettings.costs.thisMonth")} ·{" "}
                <span dir="ltr">{formatCostPercent(ratio, lang)}</span>
                {policy.cap_source === "default" ? ` · ${t("agentSettings.costs.defaultCap")}` : ""}
              </span>
            </div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface" role="progressbar" aria-valuenow={Math.round(ratio)} aria-valuemin={0} aria-valuemax={100}>
              <div
                className={`h-full rounded-full ${overCap ? "bg-destructive" : ratio >= 80 ? "bg-warning" : "bg-primary"}`}
                style={{ width: `${Math.min(100, ratio)}%` }}
              />
            </div>
            <p className="mt-1.5 text-[12px] text-muted-foreground">
              {t("agentSettings.costs.todaySpend").split("{amount}")[0]}
              <Money value={policy.day_spend} />
              {t("agentSettings.costs.todaySpend").split("{amount}")[1] || ""}
              {" · "}
              <Link to="/settings/usage" className="font-medium text-primary hover:underline">
                {t("agentSettings.costs.usageDetails")}
              </Link>
            </p>
          </div>

          {/* Caps: monthly ceiling, soft warning, threshold, over-cap action. */}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("agentSettings.costs.hardCap")} hint={t("agentSettings.costs.hardCapHint")} htmlFor="agent-cost-hard-cap">
              <div className="flex items-center gap-2">
                <span aria-hidden="true" className="text-[13.5px] text-muted-foreground">$</span>
                <input
                  id="agent-cost-hard-cap"
                  type="number"
                  min="0"
                  step="0.01"
                  inputMode="decimal"
                  value={hardCap}
                  onChange={(e) => setHardCap(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
                />
              </div>
            </Field>
            <Field label={t("agentSettings.costs.softCap")} hint={t("agentSettings.costs.softCapHint")} htmlFor="agent-cost-soft-cap">
              <div className="flex items-center gap-2">
                <span aria-hidden="true" className="text-[13.5px] text-muted-foreground">$</span>
                <input
                  id="agent-cost-soft-cap"
                  type="number"
                  min="0"
                  step="0.01"
                  inputMode="decimal"
                  value={softCap}
                  placeholder={t("agentSettings.costs.optional")}
                  onChange={(e) => setSoftCap(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
                />
              </div>
            </Field>
            <Field label={t("agentSettings.costs.warnThreshold")} hint={t("agentSettings.costs.warnThresholdHint")} htmlFor="agent-cost-threshold">
              <div className="flex items-center gap-2">
                <input
                  id="agent-cost-threshold"
                  type="number"
                  min="0"
                  max="100"
                  step="1"
                  inputMode="numeric"
                  value={warnThreshold}
                  onChange={(e) => setWarnThreshold(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
                />
                <span aria-hidden="true" className="text-[13.5px] text-muted-foreground">%</span>
              </div>
            </Field>
            <Field label={t("agentSettings.costs.onExceed")} hint={t("agentSettings.costs.onExceedHint")}>
              <Segmented
                value={onExceed}
                ariaLabel={t("agentSettings.costs.onExceed")}
                onChange={setOnExceed}
                options={ON_EXCEED_MODES.map((mode) => ({ value: mode, label: t(`agentSettings.costs.onExceed.${mode}`) }))}
              />
            </Field>
          </div>

          {/* Per-agent spend, read-only: who used what this month. */}
          {policy.agents?.length ? (
            <div>
              <p className="text-[13px] font-medium">{t("agentSettings.costs.byAgent")}</p>
              <ul className="mt-2 divide-y divide-border rounded-lg border border-border">
                {policy.agents.map((row) => (
                  <li key={row.agent_id ?? "platform"} className="flex items-baseline justify-between gap-3 px-3 py-2 text-[13px]">
                    <span>{row.agent_id === null ? t("agentSettings.costs.platform") : (DEFAULT_COST_NAMES[row.name] ? t(DEFAULT_COST_NAMES[row.name]) : row.name)}</span>
                    <Money value={row.cost} className="font-medium" />
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* Model gating: expensive models off until the owner opts in. */}
          <div className="space-y-3 rounded-xl border border-border bg-surface/50 p-3">
            <ToggleRow
              label={t("agentSettings.costs.gating")}
              hint={t("agentSettings.costs.gatingHint")}
              checked={gatingEnabled}
              onChange={setGatingEnabled}
            />
            {gatingEnabled ? (
              <ul className="space-y-2">
                {(models.models ?? []).map((m) => (
                  <li key={m.alias} className="flex items-start justify-between gap-3">
                    <span>
                      <span className="block text-[13px] font-medium">
                        {t(`agentSettings.costs.model.${m.alias}`, m.alias)}
                        {m.tier === "expensive" ? (
                          <span className="ms-2 rounded-full bg-warning/15 px-2 py-0.5 text-[11px] font-medium text-warning">
                            {t("agentSettings.costs.expensive")}
                          </span>
                        ) : null}
                      </span>
                      <span className="mt-0.5 block text-[12px] text-muted-foreground">
                        {m.model ?? t("agentSettings.costs.unconfigured")}
                        {m.tier === "expensive" ? ` — ${t(`agentSettings.costs.model.${m.alias}Hint`, "")}` : ""}
                      </span>
                    </span>
                    <input
                      type="checkbox"
                      role="switch"
                      aria-label={t(`agentSettings.costs.model.${m.alias}`, m.alias)}
                      checked={allowedAliases.includes(m.alias)}
                      disabled={!m.configured}
                      onChange={(e) => toggleAlias(m.alias, e.target.checked)}
                      className="relative mt-1 h-7 w-12 shrink-0 cursor-pointer appearance-none rounded-full border border-muted-foreground/60 bg-muted-foreground/50 transition-colors checked:border-primary checked:bg-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-40 before:absolute before:left-0.5 before:top-0.5 before:h-[22px] before:w-[22px] before:rounded-full before:border before:border-black/15 before:bg-white before:shadow before:transition-transform before:content-[''] checked:before:translate-x-5"
                    />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[12px] leading-6 text-muted-foreground">{t("agentSettings.costs.gatingOffHint")}</p>
            )}
          </div>
        </>
      )}
    </AgentSection>
  );
}
