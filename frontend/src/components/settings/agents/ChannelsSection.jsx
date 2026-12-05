/** Channels & tools: which channels the agent replies on, and which store tools
 *  it may use.
 *
 *  The tools list is read-only here: the tool set comes from the agent registry
 *  (the agent's allowed_tools), and narrowing it is a publish-time tool policy,
 *  not a settings toggle. The channels are the choice the owner makes.
 */

import React from "react";
import { useT } from "@/lib/i18n";
import AgentSection, { Field } from "./AgentSection";
import { CHANNEL_OPTIONS } from "@/lib/agentSettings";

export default function ChannelsSection({ agent, canSave, onSave }) {
  const t = useT();
  const initial = Array.isArray(agent?.channels) && agent.channels.length > 0 ? agent.channels : [...CHANNEL_OPTIONS];
  const [channels, setChannels] = React.useState(initial);
  const tools = Array.isArray(agent?.allowed_tools) ? agent.allowed_tools : [];

  React.useEffect(() => {
    setChannels(Array.isArray(agent?.channels) && agent.channels.length > 0 ? agent.channels : [...CHANNEL_OPTIONS]);
  }, [agent?.id]);

  const toggle = (channel) =>
    setChannels((cur) =>
      cur.includes(channel) ? cur.filter((c) => c !== channel) : [...cur, channel],
    );

  const save = () => onSave({ channels });

  return (
    <AgentSection
      testId="agent-channels"
      title={t("agentSettings.sections.channels")}
      desc={t("agentSettings.channels.desc")}
      onSave={save}
      saveDisabled={!canSave}
    >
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
                className={`rounded-lg border px-3 py-1.5 text-[12.5px] font-medium transition-colors ${
                  on
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border bg-surface text-muted-foreground hover:text-foreground"
                }`}
              >
                {t(`agentSettings.channels.${channel}`)}
              </button>
            );
          })}
        </div>
      </Field>
      <Field label={t("agentSettings.channels.tools")} hint={t("agentSettings.channels.toolsHint")}>
        {tools.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5">
            {tools.map((tool) => (
              <li
                key={tool}
                className="rounded-md bg-surface px-2 py-1 font-mono text-[11.5px] text-muted-foreground"
              >
                {tool}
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
