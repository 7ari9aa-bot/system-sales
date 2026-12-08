/** Memory, in its new home: the same MemoryPanel that lived on the chat page
 *  (same list, add/edit/delete/clear-all, habit suggestions, on/off toggle),
 *  plus the auto-save choice above it.
 *
 *  Owner memory belongs to the store assistant only: it is never shared with
 *  staff or customers, and the reply agent does not read it. On the reply-agent
 *  tab this section says that instead of showing a list that is not its own.
 *
 *  Auto-save is ON by default (HAMED's decision): the agent summarises important
 *  things into memory and the chat shows an inline "Memory updated" notice, so
 *  the owner can delete anything they did not want saved.
 *
 *  Two save models, two cards — they used to share one card and one Save
 *  button, which read as broken: the memory list saves every edit immediately
 *  on its own API, while the auto-save choice needs the Save button. The
 *  toggle now lives in its own card with its own Save button, and the list
 *  card says its edits save immediately.
 *
 *  The auto-save choice is three-state, not a toggle: ON, OFF, or INHERIT the
 *  tenant setting (NULL in the row). A toggle could only ever send a boolean,
 *  so inherit was unreachable after the first save and NULL silently read as
 *  ON. The inherit row shows the tenant's effective value, read from the same
 *  GET /ai/owner-memory the list already uses.
 */

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import AgentSection, { Field, Segmented } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import MemoryPanel from "@/components/salesAssistant/MemoryPanel";
import { AGENT_KINDS } from "@/lib/agentSettings";

const AUTO_SAVE_MODES = ["on", "inherit", "off"];

/** The row value (true/false/null) as the choice the owner sees. NULL is
 *  inherit, not ON: the old toggle read it as ON because `!== false`. */
export function autoSaveMode(value) {
  if (value === true) return "on";
  if (value === false) return "off";
  return "inherit";
}

/** The choice back to the row value. Inherit sends NULL, so it stays
 *  reachable — the old toggle always sent a boolean and erased it. */
export function autoSaveValue(mode) {
  if (mode === "on") return true;
  if (mode === "off") return false;
  return null;
}

function AutoSaveCard({ agent, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const saved = autoSaveMode(agent?.memory_auto_save);
  const [mode, setMode, dirty, markSaved] = useAgentDraft(agent?.id, () => saved);

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "memory", dirty);
  }, [agent?.id, dirty, onDirtyChange]);
  // The tenant setting inherit follows: GET /ai/owner-memory's `enabled`.
  // MemoryPanel reads the same query key, so this is one cached fetch.
  const ownerMemory = useQuery({
    queryKey: ["owner-memory"],
    queryFn: () => api("/ai/owner-memory"),
  });
  const tenantEnabled = ownerMemory.data?.enabled !== false;

  const save = async () => {
    const result = await onSave({ memory_auto_save: autoSaveValue(mode) });
    if (!result?.unstored?.length) markSaved(mode);
    return result;
  };

  return (
    <AgentSection
      id="agent-memory"
      draftKey={mode}
      testId="agent-memory-autosave"
      title={t("agentSettings.sections.memory")}
      desc={t("agentSettings.memory.desc")}
      onSave={save}
      saveDisabled={!canSave || mode === saved}
      dirty={dirty}
    >
      <Field label={t("agentSettings.memory.autoSave")} hint={t("agentSettings.memory.autoSaveHint")}>
        <Segmented
          ariaLabel={t("agentSettings.memory.autoSave")}
          value={mode}
          onChange={setMode}
          options={AUTO_SAVE_MODES.map((value) => ({
            value,
            label: t(`agentSettings.memory.autoSave.${value}`),
          }))}
        />
        {mode === "inherit" && ownerMemory.data ? (
          <p className="mt-2 text-[12px] text-muted-foreground">
            {t("agentSettings.memory.inheritEffective").replace(
              "{state}",
              t(`agentSettings.memory.autoSave.${tenantEnabled ? "on" : "off"}`),
            )}
          </p>
        ) : null}
      </Field>
    </AgentSection>
  );
}

export default function MemorySection({ agent, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const isAssistant = agent?.kind === AGENT_KINDS.assistant;

  if (!isAssistant) {
    return (
      <section id="agent-memory" data-testid="agent-memory" className="scroll-mt-24 rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
        <h2 className="text-[15px] font-semibold">{t("agentSettings.sections.memory")}</h2>
        <p className="mt-1 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.memory.onlyAssistant")}
        </p>
      </section>
    );
  }

  return (
    <>
      <AutoSaveCard agent={agent} canSave={canSave} onSave={onSave} onDirtyChange={onDirtyChange} />
      <section data-testid="agent-memory" className="rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
        <h2 className="text-[15px] font-semibold">{t("agentSettings.memory.listTitle")}</h2>
        <p className="mt-1 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.memory.immediateNote")}
        </p>
        <div className="mt-4 max-h-[480px] overflow-hidden rounded-xl border border-border">
          <MemoryPanel />
        </div>
      </section>
    </>
  );
}
