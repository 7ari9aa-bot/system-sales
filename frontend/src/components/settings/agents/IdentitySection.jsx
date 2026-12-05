/** Identity: the agent's name and its avatar.
 *
 *  The avatar is initials in a coloured tile — there is no avatar upload on the
 *  server yet, so the page does not offer one it cannot store. Per-agent
 *  language is not offered either: the backend has no field for it (the
 *  personality validator drops unknown keys), so a language select here would
 *  reset on every reload and the save check would wrongly report the whole
 *  personality as unstored. If a per-agent language is wanted, it needs a
 *  backend field first.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";

function initials(name) {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return parts.slice(0, 2).map((p) => p[0]).join("").toUpperCase();
}

export default function IdentitySection({ agent, canSave, onSave }) {
  const t = useT();
  const [name, setName] = React.useState(agent?.name ?? "");

  React.useEffect(() => {
    setName(agent?.name ?? "");
  }, [agent?.id]);

  const save = () => onSave({ name: name.trim() || agent.name });

  return (
    <AgentSection
      testId="agent-identity"
      title={t("agentSettings.sections.identity")}
      desc={t("agentSettings.identity.desc")}
      canSave={canSave}
      onSave={save}
      saveDisabled={!canSave}
    >
      <div className="flex items-center gap-3">
        <span
          aria-hidden
          className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-primary/10 font-display text-[18px] font-semibold text-primary"
        >
          {initials(name)}
        </span>
        <p className="text-[12.5px] text-muted-foreground">{t("agentSettings.identity.avatarHint")}</p>
      </div>
      <Field label={t("agentSettings.identity.name")} hint={t("agentSettings.identity.nameHint")}>
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={255}
          className="w-full max-w-md rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
        />
      </Field>
    </AgentSection>
  );
}
