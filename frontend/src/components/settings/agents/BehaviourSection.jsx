/** Behaviour & limits: what the agent may do without asking, and when it hands
 *  over to a human.
 *
 *  The autonomy boundary is per action, and it defaults to Confirm-first for
 *  every money action (refund, order change, discount, address change) — the
 *  Zendesk rule: in copilot/internal mode a write waits for Confirm; in
 *  autonomous/customer mode it executes only inside a pre-approved procedure.
 *  Nothing here leaves the boundary implicit.
 *
 *  The money controls belong to the reply agent only: the store assistant is
 *  read-only (human-in-the-loop) and runs no money action, so on its tab the
 *  selects are replaced by a line saying so instead of offering a choice that
 *  means nothing. Handoff rules stay on both tabs — the assistant hands a
 *  question to a human too.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import { AGENT_KINDS, AUTONOMY_ACTIONS, AUTONOMY_MODES, normalizeAutonomy } from "@/lib/agentSettings";

export default function BehaviourSection({ agent, canSave, onSave }) {
  const t = useT();
  const isAssistant = agent?.kind === AGENT_KINDS.assistant;
  const [autonomy, setAutonomy] = useAgentDraft(agent?.id, () => normalizeAutonomy(agent?.autonomy));
  const [handoff, setHandoff] = useAgentDraft(agent?.id, () => agent?.handoff_rules ?? "");

  const save = () => onSave({ autonomy, handoff_rules: handoff });

  return (
    <AgentSection
      testId="agent-behaviour"
      title={t("agentSettings.sections.behaviour")}
      desc={t("agentSettings.behaviour.desc")}
      onSave={save}
      saveDisabled={!canSave}
    >
      {isAssistant ? (
        <p className="rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.behaviour.assistantOnly")}
        </p>
      ) : (
        AUTONOMY_ACTIONS.map((action) => (
          <Field
            key={action}
            label={t(`agentSettings.behaviour.${action}`)}
            htmlFor={`agent-autonomy-${action}`}
          >
            <select
              id={`agent-autonomy-${action}`}
              value={autonomy[action]}
              onChange={(e) => setAutonomy((cur) => ({ ...cur, [action]: e.target.value }))}
              className="rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
            >
              {AUTONOMY_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {t(`agentSettings.behaviour.autonomy.${mode}`)}
                </option>
              ))}
            </select>
          </Field>
        ))
      )}
      <Field
        label={t("agentSettings.behaviour.handoff")}
        hint={t("agentSettings.behaviour.handoffHint")}
        htmlFor="agent-handoff"
      >
        <textarea
          id="agent-handoff"
          value={handoff}
          onChange={(e) => setHandoff(e.target.value)}
          rows={3}
          className="w-full resize-y rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] leading-6 outline-none focus:border-primary/40"
        />
      </Field>
    </AgentSection>
  );
}
