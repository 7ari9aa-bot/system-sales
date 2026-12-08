/** Knowledge (settings v2): the texts the agent answers from, over the real
 *  /ai/knowledge list + ingest endpoints. Honest limits, no fake controls:
 *  products/prices/stock are read live (no sync toggle exists or is
 *  needed), custom reply hours have no backend yet, and store policies keep
 *  their one editor on the returns page — this section only links there. */

import React from "react";
import { Link } from "react-router-dom";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { Field } from "./AgentSection";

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
    <section
      id="agent-knowledge"
      data-testid="agent-knowledge"
      className="scroll-mt-24 rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5"
    >
      <h2 className="text-[15px] font-semibold">{t("agentSettings.sections.knowledge")}</h2>
      <p className="mt-0.5 text-[12.5px] leading-6 text-muted-foreground">
        {t("agentSettings.knowledge.desc")}
      </p>
      <p className="mt-2 rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
        {t("agentSettings.knowledge.liveNote")}
      </p>
      <p className="mt-2 rounded-lg bg-surface px-3 py-2 text-[12.5px] leading-6 text-muted-foreground">
        {t("agentSettings.knowledge.hoursNote")}
      </p>
      <p className="mt-2 text-[12.5px] leading-6 text-muted-foreground">
        <Link to="/settings/returns" className="font-medium text-primary hover:underline">
          {t("agentSettings.knowledge.policiesLink")}
        </Link>
      </p>

      {items === null ? (
        <p role="status" className="mt-3 text-[12.5px] text-muted-foreground">
          {t("common.loading", "Loading…")}
        </p>
      ) : loadError ? (
        <p role="alert" className="mt-3 text-[12.5px] text-destructive">
          {t("agentSettings.knowledge.loadError")}{" "}
          <button type="button" onClick={load} className="underline">
            {t("common.retry", "Retry")}
          </button>
        </p>
      ) : items.length === 0 ? (
        <p className="mt-3 text-[12.5px] text-muted-foreground">{t("agentSettings.knowledge.empty")}</p>
      ) : (
        <ul className="mt-3 divide-y divide-border">
          {items.map((item) => (
            <li key={item.id} className="py-2 text-[13px] font-medium">
              {item.title}
            </li>
          ))}
        </ul>
      )}

      <div className="mt-4 space-y-3 border-t border-border pt-4">
        <Field label={t("agentSettings.knowledge.title")} htmlFor="agent-knowledge-title">
          <input
            id="agent-knowledge-title"
            type="text"
            value={title}
            maxLength={255}
            onChange={(e) => setTitle(e.target.value)}
            className="w-full max-w-md rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
          />
        </Field>
        <Field label={t("agentSettings.knowledge.text")} htmlFor="agent-knowledge-text">
          <textarea
            id="agent-knowledge-text"
            value={text}
            rows={3}
            onChange={(e) => setText(e.target.value)}
            className="w-full max-w-xl rounded-lg border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary/40"
          />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={!title.trim() || !text.trim() || adding}
            onClick={add}
            className="rounded-lg bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground disabled:opacity-50"
          >
            {adding ? t("agentSettings.knowledge.adding") : t("agentSettings.knowledge.add")}
          </button>
          {notice ? (
            <span role="status" className="text-[12.5px] font-medium text-success">
              {notice}
            </span>
          ) : null}
          {error ? (
            <span role="alert" className="text-[12.5px] text-destructive">
              {error}
            </span>
          ) : null}
        </div>
      </div>
    </section>
  );
}
