/** Channels & tools: which channels the agent replies on, and which store tools
 *  it may use.
 *
 *  The tools list is read-only here: the tool set comes from the agent registry
 *  (the agent's allowed_tools), and narrowing it is a publish-time tool policy,
 *  not a settings toggle. The channels are the choice the owner makes. Tool
 *  names are shown in the owner's words (the registry's snake_case is a
 *  developer name, not a label); a tool the dictionary does not know falls
 *  back to its registry name rather than vanishing.
 *
 *  Reply channels belong to the reply agent only: the store assistant answers
 *  no channel, so on its tab the toggles are replaced by a line saying so.
 *  Its tools stay visible — reading store data is what the assistant does.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";
import { useAgentDraft } from "./useAgentDraft";
import { AGENT_KINDS, CHANNEL_OPTIONS } from "@/lib/agentSettings";

/** A tool's label in the owner's words, from the registry's own descriptions.
 *  Unknown tools keep their registry name: inventing a description for a tool
 *  nobody documented would be worse than showing its name. */
export function toolLabel(tool, t) {
  return t(`agentSettings.channels.tool.${tool}`, tool);
}

export default function ChannelsSection({ agent, canSave, onSave, onDirtyChange }) {
  const t = useT();
  const isAssistant = agent?.kind === AGENT_KINDS.assistant;
  // null/undefined = never configured (all channels); [] = owner unchecked
  // every channel (none) and must render empty, never silently all again.
  const initial = Array.isArray(agent?.channels)
    ? agent.channels.includes("*")
      ? [...CHANNEL_OPTIONS]
      : agent.channels
    : [...CHANNEL_OPTIONS];
  const [channels, setChannels, dirty, markSaved] = useAgentDraft(agent?.id, () => initial);
  const tools = Array.isArray(agent?.allowed_tools) ? agent.allowed_tools : [];

  React.useEffect(() => {
    onDirtyChange?.(agent?.id, "channels", dirty);
  }, [agent?.id, dirty, onDirtyChange]);

  const toggle = (channel) =>
    setChannels((cur) =>
      cur.includes(channel) ? cur.filter((c) => c !== channel) : [...cur, channel],
    );

  const save = async () => {
    const result = await onSave({ channels });
    if (!result?.unstored?.length) markSaved(channels);
    return result;
  };

  return (
    <AgentSection
      id="agent-channels"
      draftKey={channels.join(',')}
      testId="agent-channels"
      title={t("agentSettings.sections.channels")}
      desc={t("agentSettings.channels.desc")}
      onSave={save}
      saveDisabled={!canSave}
      dirty={dirty}
    >
      {isAssistant ? (
        <p className="rounded-[var(--ds-radius-md)] bg-[var(--ds-surface-subtle)] px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
          {t("agentSettings.channels.assistantOnly")}
        </p>
      ) : (
        <Field label={t("agentSettings.channels.replyOn")}>
          <div className="flex flex-wrap gap-1.5">
            {CHANNEL_OPTIONS.map((channel) => {
              const on = channels.includes(channel);
              return (
                <button
                  key={channel}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(channel)}
                  className={`min-h-11 rounded-[var(--ds-radius-md)] border px-3 py-1.5 text-[12.5px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)] active:bg-[var(--ds-selected)] ${
                    on
                      ? "border-[var(--ds-action)] bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]"
                      : "border-[var(--ds-line-strong)] bg-[var(--ds-surface)] text-[var(--ds-ink-muted)] hover:bg-[var(--ds-surface-subtle)] hover:text-[var(--ds-ink)]"
                  }`}
                >
                  {t(`agentSettings.channels.${channel}`)}
                </button>
              );
            })}
          </div>
          {/* Facebook is named, not silently dropped: it is the Page
              posts/comments channel, not DMs, so there is no reply toggle
              for it — the Page's private messages are Messenger above. */}
          <p data-testid="agent-facebook-note" className="mt-2 max-w-xl text-[12px] leading-6 text-muted-foreground">
            {t("agentSettings.channels.facebookNote")}
          </p>
        </Field>
      )}
      <Field label={t("agentSettings.channels.tools")} hint={t("agentSettings.channels.toolsHint")}>
        {tools.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5">
            {tools.map((tool) => (
              <li
                key={tool}
                className="rounded-[var(--ds-radius-sm)] bg-[var(--ds-surface-subtle)] px-2 py-1 text-[12px] text-[var(--ds-ink-muted)]"
              >
                {toolLabel(tool, t)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[12.5px] text-muted-foreground">{t("agentSettings.channels.toolsNone")}</p>
        )}
      </Field>
    </AgentSection>
  );
}
