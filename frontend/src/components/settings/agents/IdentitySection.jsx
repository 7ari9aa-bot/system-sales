/** Identity: the agent's name and its avatar.
 *
 *  The avatar is initials in a coloured tile — there is no avatar upload on the
 *  server yet, so the page does not offer one it cannot store. Per-agent
 *  language is not offered either: the backend has no field for it (the
 *  personality validator drops unknown keys), so a language select here would
 *  reset on every reload and the save check would wrongly report the whole
 *  personality as unstored. If a per-agent language is wanted, it needs a
 *  backend field first. The section says where dialect IS set instead (the AI
 *  dialect section on this same page), so an owner looking for language finds it.
 *
 *  The name is a per-agent draft: switching tabs keeps what was typed. An
 *  empty name cannot be saved — the Save button stays disabled and the field
 *  says so, instead of silently restoring the old name.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import { AGENT_KINDS, isDefaultAgentName } from "@/lib/agentSettings";

function initials(name) {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return parts.slice(0, 2).map((p) => p[0]).join("").toUpperCase();
}

/** The name the field shows: the translated kind label while the stored
 *  name is still the English registry default the tenant was seeded with
 *  (UX pass 2026-12-06, bug 3 — "Sales Intelligence Agent" sat untranslated
 *  in the Arabic UI). A name the owner chose is shown as-is. The draft is
 *  seeded from this same value, so showing the translation does not mark
 *  the section dirty; saving stores the translated label as the name. */
function displayAgentName(agent, t) {
  if (!agent) return "";
  if (isDefaultAgentName(agent)) {
    return agent.kind === AGENT_KINDS.assistant
      ? t("settings.agents.storeAssistant")
      : t("settings.agents.replyAgent");
  }
  return agent.name ?? "";
}

export default function IdentitySection({ agent, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const [name, setName, dirty, markSaved] = useAgentDraft(agent?.id, () =>
    displayAgentName(agent, t),
  );

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "identity", dirty);
  }, [agent?.id, dirty, onDirtyChange]);

  const empty = !name.trim();
  const save = async () => {
    if (empty) throw new Error(t("agentSettings.identity.nameRequired"));
    const result = await onSave({ name: name.trim() });
    if (!result?.unstored?.length) markSaved(name);
    return result;
  };

  return (
    <AgentSection
      id="agent-identity"
      testId="agent-identity"
      draftKey={name}
      title={t("agentSettings.sections.identity")}
      desc={t("agentSettings.identity.desc")}
      canSave={canSave}
      onSave={save}
      saveDisabled={!canSave || empty}
      dirty={dirty}
    >
      <div className="flex items-center gap-3">
        <span
          aria-hidden
          className="grid h-[46px] w-[46px] shrink-0 place-items-center rounded-[14px] bg-[var(--st-accent)] text-[18px] font-bold text-white"
        >
          {initials(name)}
        </span>
        <p className="text-[12.5px] text-muted-foreground">{t("agentSettings.identity.avatarHint")}</p>
      </div>
      <Field
        label={t("agentSettings.identity.name")}
        hint={t("agentSettings.identity.nameHint")}
        htmlFor="agent-name"
      >
        <input
          id="agent-name"
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={255}
          className="w-full max-w-md rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
        />
        {empty ? (
          <p role="alert" className="mt-1 text-[12px] text-destructive">
            {t("agentSettings.identity.nameRequired")}
          </p>
        ) : null}
      </Field>
      <p className="text-[12.5px] leading-6 text-muted-foreground">
        {t("agentSettings.identity.dialectNote")}{" "}
        <a href="#agent-dialect" className="font-medium text-primary hover:underline">
          {t("agentSettings.sections.dialect")}
        </a>
      </p>
    </AgentSection>
  );
}
