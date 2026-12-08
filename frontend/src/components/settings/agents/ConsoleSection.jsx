/** Running & approvals (settings v2): the AI-console functions on the agent
 *  page itself — provision a missing agent, start/stop each agent, decide
 *  pending approvals, and see usage. These used to live only on
 *  /settings/ai, so the owner edited the agent in one place and ran it in
 *  another. Same endpoints, same optimistic-concurrency version header. */

import React from "react";
import { useT } from "@/lib/i18n";
import { api, apiCached, invalidateCache } from "@/lib/api";
import useApprovals from "@/hooks/useApprovals";
import useUsageSummary from "@/hooks/useUsageSummary";
import { approvalEntityLabel, approvalPayloadLines, approvalRiskLabel } from "@/lib/approvalPayload";
import { formatCurrency } from "@/lib/regional";
import { isDefaultAgentName } from "@/lib/agentSettings";

const KIND_LABEL_KEY = {
  sales_intelligence: "settings.agents.storeAssistant",
  customer: "settings.agents.replyAgent",
};

export default function ConsoleSection({ agents, onAgentsChange }) {
  const t = useT();
  const approvals = useApprovals();
  const usage = useUsageSummary();
  const [kinds, setKinds] = React.useState([]);
  const [busy, setBusy] = React.useState("");
  const [error, setError] = React.useState("");
  const [resolved, setResolved] = React.useState(() => new Set());

  React.useEffect(() => {
    let alive = true;
    apiCached("/ai/agent-kinds")
      .then((rows) => alive && setKinds(Array.isArray(rows) ? rows : []))
      .catch(() => alive && setKinds([]));
    return () => {
      alive = false;
    };
  }, []);

  const nameOf = (row) =>
    isDefaultAgentName(row) || !row?.name
      ? t(KIND_LABEL_KEY[row?.kind] ?? "settings.agents.replyAgent")
      : row.name;
  const provisioned = new Set((agents ?? []).map((a) => a.kind));
  const missing = kinds.filter((k) => !provisioned.has(k.kind));
  const pending = (approvals?.items ?? []).filter((item) => !resolved.has(item.id));
  const tokens = usage?.totals
    ? (usage.totals.tokens_in ?? 0) + (usage.totals.tokens_out ?? 0)
    : null;
  const cost = usage?.totals?.cost ?? null;

  async function act(key, fn) {
    setBusy(key);
    setError("");
    try {
      await fn();
    } catch (err) {
      setError(err?.message || t("agentSettings.console.error"));
    } finally {
      setBusy("");
    }
  }

  const provision = (kindDef) =>
    act(`provision-${kindDef.kind}`, async () => {
      await api("/ai/agents", {
        method: "POST",
        body: {
          kind: kindDef.kind,
          name: kindDef.name,
          model: kindDef.default_model,
          description: kindDef.description,
        },
      });
      invalidateCache("/ai/agents");
      invalidateCache("/ai/agent-kinds");
      await onAgentsChange?.();
    });

  const toggle = (agent) =>
    act(`toggle-${agent.id}`, async () => {
      await api(`/ai/agents/${agent.id}`, {
        method: "PATCH",
        body: { is_active: !agent.is_active },
        headers: { "If-Match": `"${agent.version}"` },
      });
      invalidateCache("/ai/agents");
      await onAgentsChange?.();
    });

  const decide = (item, decision) =>
    act(`approval-${item.id}`, async () => {
      await api(`/ai/approvals/${item.id}/decide`, { method: "POST", body: { decision } });
      invalidateCache("/ai/approvals?status=PENDING");
      setResolved((cur) => new Set(cur).add(item.id));
    });

  return (
    <section
      id="agent-console"
      data-testid="agent-console"
      className="scroll-mt-24 rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5"
    >
      <h2 className="text-[15px] font-semibold">{t("agentSettings.sections.console")}</h2>
      <p className="mt-0.5 text-[12.5px] leading-6 text-muted-foreground">
        {t("agentSettings.console.desc")}
      </p>

      {error ? (
        <p role="alert" className="mt-3 rounded-lg bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive">
          {error}
        </p>
      ) : null}

      <ul className="mt-3 divide-y divide-border">
        {(agents ?? []).map((agent) => (
          <li key={agent.id} className="flex flex-wrap items-center gap-3 py-2.5">
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13.5px] font-medium">{nameOf(agent)}</span>
              <span className="text-[12px] text-muted-foreground">
                {agent.is_active ? t("agentSettings.console.active") : t("agentSettings.console.inactive")}
              </span>
            </span>
            <button
              type="button"
              disabled={busy === `toggle-${agent.id}`}
              onClick={() => toggle(agent)}
              className="rounded-lg border border-border px-3 py-1.5 text-[12.5px] font-medium hover:bg-surface disabled:opacity-50"
            >
              {t(agent.is_active ? "agentSettings.console.stop" : "agentSettings.console.start").replace(
                "{name}",
                nameOf(agent),
              )}
            </button>
          </li>
        ))}
        {missing.map((kindDef) => (
          <li key={kindDef.kind} className="flex flex-wrap items-center gap-3 py-2.5">
            <span className="min-w-0 flex-1 text-[13.5px] font-medium">
              {t(KIND_LABEL_KEY[kindDef.kind] ?? "settings.agents.replyAgent")}
            </span>
            <button
              type="button"
              disabled={busy === `provision-${kindDef.kind}`}
              onClick={() => provision(kindDef)}
              className="rounded-lg bg-primary px-3 py-1.5 text-[12.5px] font-medium text-primary-foreground disabled:opacity-50"
            >
              {busy === `provision-${kindDef.kind}`
                ? t("agentSettings.console.provisioning")
                : t("agentSettings.console.provision").replace(
                    "{name}",
                    t(KIND_LABEL_KEY[kindDef.kind] ?? "settings.agents.replyAgent"),
                  )}
            </button>
          </li>
        ))}
      </ul>

      <h3 className="mt-4 text-[13.5px] font-semibold">
        {t("agentSettings.console.approvals")}
        {pending.length > 0 ? ` (${pending.length}${approvals?.truncated ? "+" : ""})` : ""}
      </h3>
      {approvals == null ? (
        <p role="status" className="mt-1 text-[12.5px] text-muted-foreground">
          {t("common.loading", "Loading…")}
        </p>
      ) : approvals.error ? (
        <p role="alert" className="mt-1 text-[12.5px] text-destructive">
          {approvals.error}{" "}
          <button type="button" onClick={approvals.retry} className="underline">
            {t("common.retry", "Retry")}
          </button>
        </p>
      ) : pending.length === 0 ? (
        <p className="mt-1 text-[12.5px] text-muted-foreground">{t("agentSettings.console.noApprovals")}</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {pending.slice(0, 5).map((item) => (
            <li key={item.id} className="rounded-lg border border-border px-3 py-2.5">
              <p className="text-[12.5px] font-medium">{item.action}</p>
              <p className="mt-0.5 text-[11.5px] text-muted-foreground">
                {approvalRiskLabel(t, item.risk_level)} · {approvalEntityLabel(t, item.entity_type)}
              </p>
              {item.payload && Object.keys(item.payload).length > 0 ? (
                <dl className="mt-1 space-y-0.5 text-[11.5px] text-muted-foreground">
                  {approvalPayloadLines(item.payload, t).map(({ key, label, display }) => (
                    <div key={key} className="flex gap-1.5">
                      <dt className="shrink-0 font-medium">{label}</dt>
                      <dd className="min-w-0 break-all">{display}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
              <span className="mt-2 flex gap-2">
                <button
                  type="button"
                  disabled={busy === `approval-${item.id}`}
                  onClick={() => decide(item, "APPROVED")}
                  className="rounded-md bg-success/10 px-2.5 py-1 text-[12px] font-medium text-success disabled:opacity-50"
                >
                  {t("agentSettings.console.approve")}
                </button>
                <button
                  type="button"
                  disabled={busy === `approval-${item.id}`}
                  onClick={() => decide(item, "REJECTED")}
                  className="rounded-md bg-destructive/10 px-2.5 py-1 text-[12px] font-medium text-destructive disabled:opacity-50"
                >
                  {t("agentSettings.console.reject")}
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}

      <h3 className="mt-4 text-[13.5px] font-semibold">{t("agentSettings.console.usage")}</h3>
      {usage?.error ? (
        <p role="status" className="mt-1 text-[12.5px] text-muted-foreground">
          {usage.error}{" "}
          <button type="button" onClick={usage.retry} className="text-primary underline">
            {t("common.retry", "Retry")}
          </button>
        </p>
      ) : (
        <p className="mt-1 text-[12.5px] text-muted-foreground">
          {tokens == null ? "—" : tokens.toLocaleString()} {t("agentSettings.console.tokens")}
          {" · "}
          {t("agentSettings.console.spend")}:{" "}
          {cost == null ? "—" : formatCurrency(Number(cost), false, "USD")}
        </p>
      )}
    </section>
  );
}
