/** The customer agent's seven settings, in the one agent section.
 *
 *  They used to live on the AI console (`/settings/ai/customer-agent`, the
 *  Center's registry page for the `customer_agent` domain): the same
 *  assistant, edited in a second place, under a different name, with a
 *  different save. The nine /settings/ai/:page governance views are gone
 *  (2026-12-07 merge) — this section is the one editor for all seven keys,
 *  next to the agent editor on /settings/agents.
 *
 *  What each key controls (registry `customer_agent.*`, all tenant scope,
 *  saved through the same POST /settings/bulk the Center used):
 *    - `enabled` — the master switch: off, and the customer agent answers
 *      nobody at all;
 *    - `formality` — how formal the agent sounds (formal/friendly/casual);
 *    - `response_language` — the language the agent answers in (ar/en/auto);
 *    - `handoff_enabled` — whether the agent may hand a conversation to a
 *      human;
 *    - `max_turns_before_handoff` — how many turns before that handoff;
 *    - `show_prices` / `show_stock` — whether the agent may quote prices and
 *      stock from the catalog.
 *
 *  The section reads its labels and descriptions from the registry
 *  definitions, so a registry wording change lands here without a frontend
 *  edit — only the enum option labels are local.
 */

import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { useSettings } from "@/components/settings/useSettings";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import AgentSection, { Field, Segmented, ToggleRow } from "./AgentSection";

export const CUSTOMER_KEYS = Object.freeze({
  enabled: "customer_agent.enabled",
  formality: "customer_agent.formality",
  responseLanguage: "customer_agent.response_language",
  handoffEnabled: "customer_agent.handoff_enabled",
  maxTurnsBeforeHandoff: "customer_agent.max_turns_before_handoff",
  showPrices: "customer_agent.show_prices",
  showStock: "customer_agent.show_stock",
});

/** Map a useSettings save outcome onto the AgentSection contract: a key the
 *  server refused to store is reported as unstored, never as saved. Pure. */
export function customerSaveResult(outcome) {
  if (outcome?.failed?.length) return { unstored: outcome.failed };
  return { unstored: [] };
}

const FORMALITY_OPTIONS = ["formal", "friendly", "casual"];
const LANGUAGE_OPTIONS = ["ar", "en", "auto"];

export default function CustomerAgentSection({ onDirtyChange }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const s = useSettings({ domain: "customer_agent" });
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;

  // The page guards the tab from closing while anything is unsaved: this
  // section is not per-agent, so it reports under its own id.
  React.useEffect(() => {
    onDirtyChange?.("customer-agent", "customer", s.dirty);
  }, [s.dirty, onDirtyChange]);

  const defLabel = (key) => {
    const def = (s.defs ?? []).find((row) => row.key === key);
    if (!def) return key;
    return (isAr ? def.label_ar : def.label_en) || key;
  };
  const defDesc = (key) => {
    const def = (s.defs ?? []).find((row) => row.key === key);
    if (!def) return "";
    return (isAr ? def.description_ar : def.description_en) || "";
  };

  const save = async () => {
    const outcome = await s.save();
    return customerSaveResult(outcome);
  };

  const enabled = s.values[CUSTOMER_KEYS.enabled] ?? true;
  const formality = s.values[CUSTOMER_KEYS.formality] ?? "friendly";
  const responseLanguage = s.values[CUSTOMER_KEYS.responseLanguage] ?? "ar";
  const handoffEnabled = s.values[CUSTOMER_KEYS.handoffEnabled] ?? true;
  const maxTurns = s.values[CUSTOMER_KEYS.maxTurnsBeforeHandoff] ?? 5;
  const showPrices = s.values[CUSTOMER_KEYS.showPrices] ?? true;
  const showStock = s.values[CUSTOMER_KEYS.showStock] ?? true;

  return (
    <AgentSection
      title={t("agentSettings.customer.title")}
      desc={t("agentSettings.customer.desc")}
      onSave={save}
      saveDisabled={!mayWrite || s.loading}
      dirty={s.dirty}
      id="customer-agent"
      draftKey={JSON.stringify(s.values)}
      testId="customer-agent-section"
    >
      {s.loading ? (
        <p role="status" className="text-[13px] text-muted-foreground">
          {t("settings.agents.loading")}
        </p>
      ) : (
        <fieldset disabled={!mayWrite} className="grid gap-4 sm:grid-cols-2">
          <ToggleRow
            label={defLabel(CUSTOMER_KEYS.enabled)}
            hint={defDesc(CUSTOMER_KEYS.enabled)}
            checked={Boolean(enabled)}
            onChange={(checked) => s.setValue(CUSTOMER_KEYS.enabled, checked)}
          />
          <Field label={defLabel(CUSTOMER_KEYS.formality)} hint={defDesc(CUSTOMER_KEYS.formality)}>
            <Segmented
              value={formality}
              ariaLabel={defLabel(CUSTOMER_KEYS.formality)}
              options={FORMALITY_OPTIONS.map((value) => ({
                value,
                label: t(`settings.enum.customer_agent.formality.${value}`, value),
              }))}
              onChange={(value) => s.setValue(CUSTOMER_KEYS.formality, value)}
            />
          </Field>
          <Field label={defLabel(CUSTOMER_KEYS.responseLanguage)} hint={defDesc(CUSTOMER_KEYS.responseLanguage)}>
            <Segmented
              value={responseLanguage}
              ariaLabel={defLabel(CUSTOMER_KEYS.responseLanguage)}
              options={LANGUAGE_OPTIONS.map((value) => ({
                value,
                label: t(`settings.enum.customer_agent.response_language.${value}`, value),
              }))}
              onChange={(value) => s.setValue(CUSTOMER_KEYS.responseLanguage, value)}
            />
          </Field>
          <ToggleRow
            label={defLabel(CUSTOMER_KEYS.handoffEnabled)}
            hint={defDesc(CUSTOMER_KEYS.handoffEnabled)}
            checked={Boolean(handoffEnabled)}
            onChange={(checked) => s.setValue(CUSTOMER_KEYS.handoffEnabled, checked)}
          />
          <Field label={defLabel(CUSTOMER_KEYS.maxTurnsBeforeHandoff)} hint={defDesc(CUSTOMER_KEYS.maxTurnsBeforeHandoff)}>
            <input
              type="number"
              min={0}
              max={50}
              step={1}
              aria-label={defLabel(CUSTOMER_KEYS.maxTurnsBeforeHandoff)}
              value={typeof maxTurns === "number" ? maxTurns : 5}
              onChange={(event) => {
                const next = Number.parseInt(event.target.value, 10);
                if (!Number.isNaN(next)) s.setValue(CUSTOMER_KEYS.maxTurnsBeforeHandoff, next);
              }}
              className="h-[38px] w-24 rounded-lg border border-border bg-background px-3 text-[13px]"
            />
          </Field>
          <ToggleRow
            label={defLabel(CUSTOMER_KEYS.showPrices)}
            hint={defDesc(CUSTOMER_KEYS.showPrices)}
            checked={Boolean(showPrices)}
            onChange={(checked) => s.setValue(CUSTOMER_KEYS.showPrices, checked)}
          />
          <ToggleRow
            label={defLabel(CUSTOMER_KEYS.showStock)}
            hint={defDesc(CUSTOMER_KEYS.showStock)}
            checked={Boolean(showStock)}
            onChange={(checked) => s.setValue(CUSTOMER_KEYS.showStock, checked)}
          />
        </fieldset>
      )}
      {s.conflict ? (
        <p role="alert" className="text-[12.5px] text-destructive">
          {s.conflict.message}
        </p>
      ) : null}
      {!mayWrite ? (
        <p className="text-[12.5px] text-muted-foreground">{t("settings.access.readOnly")}</p>
      ) : null}
    </AgentSection>
  );
}
