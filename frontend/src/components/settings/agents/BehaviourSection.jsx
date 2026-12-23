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
import { AGENT_KINDS, AUTONOMY_ACTIONS, AUTONOMY_MODES, HANDOFF_RULES_MAX_CHARS, normalizeAutonomy } from "@/lib/agentSettings";

export default function BehaviourSection({ agent, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const isAssistant = agent?.kind === AGENT_KINDS.assistant;
  const [autonomy, setAutonomy, autonomyDirty, markAutonomySaved] = useAgentDraft(agent?.id, () => normalizeAutonomy(agent?.autonomy));
  const [handoff, setHandoff, handoffDirty, markHandoffSaved] = useAgentDraft(agent?.id, () => agent?.handoff_rules ?? "");
  const dirty = autonomyDirty || handoffDirty;

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "behaviour", dirty);
  }, [agent?.id, dirty, onDirtyChange]);
  // The backend caps handoff rules at HANDOFF_RULES_MAX_CHARS: the textarea
  // enforces the same cap with a live counter (like PersonalitySection), so a
  // long paste fails visibly here instead of as a raw-English 422 on save.
  const handoffLeft = HANDOFF_RULES_MAX_CHARS - handoff.length;

  const save = async () => {
    const result = await onSave({ autonomy, handoff_rules: handoff });
    if (!result?.unstored?.length) {
      markAutonomySaved(autonomy);
      markHandoffSaved(handoff);
    }
    return result;
  };

  return (
    <AgentSection
      id="agent-behaviour"
      draftKey={`${JSON.stringify(autonomy)}|${handoff}`}
      testId="agent-behaviour"
      title={t("agentSettings.sections.behaviour")}
      desc={t("agentSettings.behaviour.desc")}
      onSave={save}
      saveDisabled={!canSave}
      dirty={dirty}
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
          maxLength={HANDOFF_RULES_MAX_CHARS}
          rows={3}
          className="w-full resize-y rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] leading-6 outline-none focus:border-primary/40"
        />
        <p className="mt-1 text-[11.5px] text-muted-foreground">
          {t("agentSettings.behaviour.left").replace("{n}", String(handoffLeft))}
        </p>
      </Field>
    </AgentSection>
  );
}
