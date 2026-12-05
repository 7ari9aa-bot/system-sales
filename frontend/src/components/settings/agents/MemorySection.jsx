/** Memory, in its new home: the same MemoryPanel that lived on the chat page
 *  (same list, add/edit/delete/clear-all, habit suggestions, on/off toggle),
 *  plus the auto-save toggle above it.
 *
 *  Owner memory belongs to the store assistant only: it is never shared with
 *  staff or customers, and the reply agent does not read it. On the reply-agent
 *  tab this section says that instead of showing a list that is not its own.
 *
 *  Auto-save is ON by default (HAMED's decision): the agent summarises important
 *  things into memory and the chat shows an inline "Memory updated" notice, so
 *  the owner can delete anything they did not want saved.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { ToggleRow } from "./AgentSection";
import MemoryPanel from "@/components/salesAssistant/MemoryPanel";
import { AGENT_KINDS } from "@/lib/agentSettings";

export default function MemorySection({ agent, canSave, onSave }) {
  const t = useT();
  const isAssistant = agent?.kind === AGENT_KINDS.assistant;
  const [autoSave, setAutoSave] = React.useState(agent?.memory_auto_save !== false);
  const [savedAutoSave, setSavedAutoSave] = React.useState(agent?.memory_auto_save !== false);

  React.useEffect(() => {
    setAutoSave(agent?.memory_auto_save !== false);
    setSavedAutoSave(agent?.memory_auto_save !== false);
  }, [agent?.id]);

  if (!isAssistant) {
    return (
      <section data-testid="agent-memory" className="rounded-2xl border border-border bg-card p-4 sm:p-5">
        <h2 className="text-[15px] font-semibold">{t("agentSettings.sections.memory")}</h2>
        <p className="mt-1 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.memory.onlyAssistant")}
        </p>
      </section>
    );
  }

  const saveAutoSave = () => onSave({ memory_auto_save: autoSave }).then((result) => {
    if (!result?.unstored?.length) setSavedAutoSave(autoSave);
    return result;
  });

  return (
    <AgentSection
      testId="agent-memory"
      title={t("agentSettings.sections.memory")}
      desc={t("agentSettings.memory.desc")}
      onSave={saveAutoSave}
      saveDisabled={!canSave || autoSave === savedAutoSave}
    >
      <ToggleRow
        label={t("agentSettings.memory.autoSave")}
        hint={t("agentSettings.memory.autoSaveHint")}
        checked={autoSave}
        onChange={setAutoSave}
      />
      <div className="max-h-[480px] overflow-hidden rounded-xl border border-border">
        <MemoryPanel />
      </div>
    </AgentSection>
  );
}
