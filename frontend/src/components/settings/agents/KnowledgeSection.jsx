/** Knowledge (settings v2): the texts the agent answers from, over the real
 *  /ai/knowledge list + ingest endpoints. Honest limits, no fake controls:
 *  products/prices/stock are read live (no sync toggle exists or is
 *  needed), custom reply hours have no backend yet, and store policies keep
 *  their one editor on the returns page — this section only links there. */

import React from "react";
import { Link } from "react-router-dom";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { AgentRailSection, Field } from "./AgentSection";
import { DsButton, Notice, PageState } from "@/components/ds";

export default function KnowledgeSection() {
  const t = useT();
  const [items, setItems] = React.useState(null);
  const [loadError, setLoadError] = React.useState(false);
  const [title, setTitle] = React.useState("");
  const [text, setText] = React.useState("");
  const [adding, setAdding] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [error, setError] = React.useState("");

  const load = React.useCallback(async () => {
    try {
      const data = await api("/ai/knowledge");
      setItems(Array.isArray(data?.items) ? data.items : []);
      setLoadError(false);
    } catch {
      setItems([]);
      setLoadError(true);
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  async function add() {
    if (!title.trim() || !text.trim() || adding) return;
    setAdding(true);
    setError("");
    setNotice("");
    try {
      await api("/ai/knowledge", {
        method: "POST",
        body: { title: title.trim(), content: text.trim(), source_type: "text" },
      });
      setTitle("");
      setText("");
      setNotice(t("agentSettings.knowledge.added"));
      await load();
    } catch (err) {
      setError(err?.message || t("agentSettings.console.error"));
    } finally {
      setAdding(false);
    }
  }

  return (
    <AgentRailSection id="agent-knowledge" testId="agent-knowledge" title={t("agentSettings.sections.knowledge")} desc={t("agentSettings.knowledge.desc")}>
      <p className="mt-2 rounded-[var(--ds-radius-md)] bg-[var(--ds-surface-subtle)] px-3 py-2 text-[12.5px] leading-6 text-[var(--ds-ink-muted)]">
        {t("agentSettings.knowledge.liveNote")}
      </p>
      <p className="mt-2 rounded-[var(--ds-radius-md)] bg-[var(--ds-surface-subtle)] px-3 py-2 text-[12.5px] leading-6 text-[var(--ds-ink-muted)]">
        {t("agentSettings.knowledge.hoursNote")}
      </p>
      <p className="mt-2 text-[12.5px] leading-6 text-muted-foreground">
        <Link to="/settings/returns" className="font-medium text-[var(--ds-link)] hover:underline focus-visible:outline-2 focus-visible:outline-[var(--ds-focus)]">
          {t("agentSettings.knowledge.policiesLink")}
        </Link>
      </p>

      {items === null ? (
        <PageState kind="loading" title={t("common.loading", "Loading…")} />
      ) : loadError ? (
        <div className="mt-3">
          <Notice
            tone="danger"
            action={{ label: t("common.retry", "Retry"), onClick: load }}
          >
            {t("agentSettings.knowledge.loadError")}
          </Notice>
        </div>
      ) : items.length === 0 ? (
        <PageState kind="empty-first" title={t("agentSettings.knowledge.empty")} />
      ) : (
        <ul className="mt-3 divide-y divide-[var(--ds-line)]">
          {items.map((item) => (
            <li key={item.id} className="py-2 text-[13px] font-medium">
              {item.title}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 space-y-3 border-t border-[var(--ds-line)] pt-4">
        <Field label={t("agentSettings.knowledge.title")} htmlFor="agent-knowledge-title">
          <input
            id="agent-knowledge-title"
            type="text"
            value={title}
            maxLength={255}
            onChange={(e) => setTitle(e.target.value)}
            className="ds-input max-w-md"
          />
        </Field>
        <Field label={t("agentSettings.knowledge.text")} htmlFor="agent-knowledge-text">
          <textarea
            id="agent-knowledge-text"
            value={text}
            rows={3}
            onChange={(e) => setText(e.target.value)}
            className="ds-input max-w-xl"
          />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <DsButton
            disabled={!title.trim() || !text.trim()}
            loading={adding}
            onClick={add}
          >
            {adding ? t("agentSettings.knowledge.adding") : t("agentSettings.knowledge.add")}
          </DsButton>
          {notice ? (
            <span role="status" className="text-[12.5px] font-medium text-success">
              {notice}
            </span>
          ) : null}
          {error ? (
            <span role="alert" className="text-[12.5px] text-[var(--ds-danger)]">
              {error}
            </span>
          ) : null}
        </div>
      </div>
    </AgentRailSection>
  );
}
