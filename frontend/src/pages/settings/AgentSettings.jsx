/** Agent Settings — split into one page per function (P3, 2026-12-16):
 *  /settings/agents is a plain index; /settings/agents/reply (وكيل الرد
 *  على العملاء), /settings/agents/assistant (مساعد المتجر) and
 *  /settings/agents/shared (المعرفة والإعدادات المشتركة) each carry only
 *  their own sections. Inside a group the order is unchanged
 *  (Publish → Identity → Personality → Voice → Memory → Behaviour →
 *  Channels → its own analytics/customer section → Cost caps).
 *  Old #customer-agent / #analytics-agent hashes land on their page.
 *
 *  Saving is verified, not assumed: after a PATCH the page re-reads the
 *  agent and checks the fields it sent came back. Saving is not
 *  publishing: the runtime executes the PUBLISHED version, so each
 *  group carries its own Publish bar, disabled while its edits are
 *  unsaved. Dirtiness is reported per agent per section; any dirty
 *  section guards the tab from closing/reloading.
 */

import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { TriangleAlert } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import {
  AGENT_KINDS,
  DEFAULT_VOICE_ID,
  agentByKind,
  diffAgentVsVersion,
  latestPublishedVersion,
  loadAgents,
  loadPublishedVersions,
  loadVoices,
  matchesSubset,
  patchAgent,
  publishAgent,
  supportsAgentConfig,
} from "@/lib/agentSettings";
import { voiceById } from "@/voice/voiceCatalog";
import IdentitySection from "@/components/settings/agents/IdentitySection";
import PersonalitySection from "@/components/settings/agents/PersonalitySection";
import PublishBar from "@/components/settings/agents/PublishBar";
import VoiceSection from "@/components/settings/agents/VoiceSection";
import MemorySection from "@/components/settings/agents/MemorySection";
import BehaviourSection from "@/components/settings/agents/BehaviourSection";
import ChannelsSection from "@/components/settings/agents/ChannelsSection";
import AnalyticsAgentSection from "@/components/settings/agents/AnalyticsAgentSection";
import CustomerAgentSection from "@/components/settings/agents/CustomerAgentSection";
import CostCapsSection from "@/components/settings/agents/CostCapsSection";
import RecordingSection from "@/components/settings/agents/RecordingSection";
import AdvancedSection from "@/components/settings/agents/AdvancedSection";
import ConsoleSection from "@/components/settings/agents/ConsoleSection";
import KnowledgeSection from "@/components/settings/agents/KnowledgeSection";
import DialectCard from "@/components/settings/DialectCard";

/** One agent's stacked section group, with its own publish state. */
function AgentGroup({ groupKey, labelKey, agent, voices, voicesFromServer, canSave, dirty, onSaveSection, onDirtyChange }) {
  const t = useT();
  const [publishing, setPublishing] = React.useState(false);
  const [publishError, setPublishError] = React.useState("");
  const [versionsError, setVersionsError] = React.useState("");
  const [published, setPublished] = React.useState(null);
  const [versionsLoaded, setVersionsLoaded] = React.useState(false);

  React.useEffect(() => {
    if (!agent?.id) return undefined;
    let alive = true;
    loadPublishedVersions(api, agent)
      .then((rows) => {
        if (!alive) return;
        setPublished(latestPublishedVersion(rows));
        setVersionsLoaded(true);
      })
      .catch((err) => {
        if (!alive) return;
        setVersionsError(err?.message || "");
        setVersionsLoaded(true);
      });
    return () => {
      alive = false;
    };
  }, [agent?.id]);

  const publish = React.useCallback(async () => {
    if (!agent || publishing) return;
    setPublishing(true);
    setPublishError("");
    try {
      const version = await publishAgent(api, agent);
      setPublished(version ?? null);
      setVersionsLoaded(true);
    } catch (err) {
      setPublishError(err?.message || "");
    } finally {
      setPublishing(false);
    }
  }, [agent, publishing]);

  const saveSection = (body) => onSaveSection(agent, body);

  return (
    <div className="rs-section-stack" data-testid={`agent-group-${groupKey}`}>
      <h2 className="rs-agent-group-head">
        {t(labelKey)}
        {dirty ? (
          <span data-testid={`group-dirty-${groupKey}`} className="inline-flex items-center">
            <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-warning" />
            <span className="sr-only">{t("agentSettings.unsaved")}</span>
          </span>
        ) : null}
      </h2>
      {!agent ? (
        <div className="rs-section-card rs-card-pad text-center">
          <p className="text-[13.5px] font-medium">{t("settings.agents.missingAgent")}</p>
          <p className="mt-1 text-[12.5px] text-muted-foreground">{t("settings.agents.missingAgentHint")}</p>
        </div>
      ) : (
        <>
          <PublishBar
            dirty={dirty}
            publishing={publishing}
            published={published}
            publishedChanges={diffAgentVsVersion(agent, published)}
            publishError={publishError}
            versionsError={versionsError}
            versionsLoaded={versionsLoaded}
            onPublish={publish}
          />
          <IdentitySection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={onDirtyChange} />
          <PersonalitySection
            agent={agent}
            voice={voiceById(voices, agent?.voice_id || DEFAULT_VOICE_ID)}
            voicesLoaded={voices.length > 0}
            canSave={canSave}
            onSave={saveSection}
            onDirtyChange={onDirtyChange}
          />
          <VoiceSection agent={agent} voices={voices} voicesFromServer={voicesFromServer} canSave={canSave} onSave={saveSection} onDirtyChange={onDirtyChange} />
          <MemorySection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={onDirtyChange} />
          <BehaviourSection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={onDirtyChange} />
          <ChannelsSection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={onDirtyChange} />
          {groupKey === "reply" ? (
            <CustomerAgentSection onDirtyChange={onDirtyChange} />
          ) : (
            <AnalyticsAgentSection onDirtyChange={onDirtyChange} />
          )}
          <CostCapsSection agent={agent} onDirtyChange={onDirtyChange} />
        </>
      )}
    </div>
  );
}

export const AGENT_PAGES = [
  { id: "reply", to: "/settings/agents/reply", labelKey: "settings.agents.replyAgent", descKey: "settings.agents.replyDesc" },
  { id: "assistant", to: "/settings/agents/assistant", labelKey: "settings.agents.storeAssistant", descKey: "settings.agents.assistantDesc" },
  { id: "shared", to: "/settings/agents/shared", labelKey: "settings.agents.shared", descKey: "settings.agents.sharedDesc" },
];

export default function AgentSettings({ page = "index" } = {}) {
  const t = useT();
  const [agents, setAgents] = React.useState(null);
  const [loadError, setLoadError] = React.useState("");
  const [voices, setVoices] = React.useState([]);
  const [voicesFromServer, setVoicesFromServer] = React.useState(false);
  const [dirtyBySection, setDirtyBySection] = React.useState({});
  const reportDirty = React.useCallback((agentId, section, dirty) => {
    if (!agentId) return;
    setDirtyBySection((cur) => {
      const prev = cur[agentId]?.[section] ?? false;
      if (prev === dirty) return cur;
      return { ...cur, [agentId]: { ...(cur[agentId] ?? {}), [section]: dirty } };
    });
  }, []);
  const agentDirty = (agentId) =>
    agentId ? Object.values(dirtyBySection[agentId] ?? {}).some(Boolean) : false;
  const anyDirty = Object.values(dirtyBySection).some((sections) =>
    Object.values(sections).some(Boolean),
  );

  React.useEffect(() => {
    if (!anyDirty) return undefined;
    const guard = (event) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [anyDirty]);

  const load = React.useCallback(async () => {
    setLoadError("");
    try {
      const rows = await loadAgents();
      setAgents(rows);
    } catch (err) {
      setLoadError(err?.message || "");
      setAgents([]);
    }
    try {
      const { voices: list, fromServer } = await loadVoices();
      setVoices(list);
      setVoicesFromServer(fromServer);
    } catch {
      setVoices([]);
      setVoicesFromServer(false);
    }
  }, []);

  const navigate = useNavigate();
  React.useEffect(() => {
    if (page === "index") {
      // Old deep links into the stacked page land on their function page.
      if (window.location.hash === "#customer-agent") navigate("/settings/agents/reply", { replace: true });
      else if (window.location.hash === "#analytics-agent") navigate("/settings/agents/assistant", { replace: true });
      return;
    }
    load();
  }, [load, page, navigate]);

  // Deep links scroll to their section once the agents render.
  React.useEffect(() => {
    if (agents === null) return;
    if (!["#analytics-agent", "#customer-agent"].includes(window.location.hash)) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, [agents]);

  const canSave = agents !== null && supportsAgentConfig(agents);

  const saveSectionFor = async (agent, body) => {
    if (!agent) throw new Error(t("agentSettings.noAgent"));
    const updated = await patchAgent(api, agent, body);
    let fresh = null;
    try {
      fresh = await api(`/ai/agents/${agent.id}`);
    } catch {
      fresh = null;
    }
    if (!fresh || typeof fresh !== "object" || !fresh.id) {
      const rows = await loadAgents();
      setAgents(rows);
      fresh = agentByKind(rows, agent.kind) ?? updated ?? null;
    } else {
      setAgents((rows) => (rows || []).map((row) => (row.id === agent.id ? { ...row, ...fresh } : row)));
    }
    const unstored = Object.keys(body).filter((key) => !matchesSubset(fresh?.[key], body[key]));
    return { unstored };
  };

  const pageMeta = AGENT_PAGES.find((entry) => entry.id === page);
  return (
    <div data-testid="agent-settings" className="rs-page w-full">
      <div className="rs-page-head">
        <h1>{pageMeta ? t(pageMeta.labelKey) : t("settings.redesign.nav.agent")}</h1>
        <p className="rs-page-subtitle">
          {page === "index"
            ? t("settings.agents.indexDesc")
            : `${t(pageMeta.descKey)} ${t("rd.agents.savePublishNote")}`}
        </p>
        {page !== "index" ? (
          <p className="rs-page-subtitle">
            <Link to="/settings/agents" className="font-semibold text-primary underline">
              {t("settings.redesign.nav.agent")}
            </Link>
          </p>
        ) : null}
      </div>

      {page === "index" ? (
        <div className="rs-section-stack" data-testid="agent-settings-index">
          {AGENT_PAGES.map((entry) => (
            <Link key={entry.id} to={entry.to} className="rs-section-card rs-card-pad" style={{ display: "block", textDecoration: "none", color: "inherit" }}>
              <span style={{ display: "block", fontSize: 15, fontWeight: 700 }}>{t(entry.labelKey)}</span>
              <span style={{ display: "block", marginTop: 4, fontSize: 13, lineHeight: 1.7, opacity: 0.75 }}>{t(entry.descKey)}</span>
            </Link>
          ))}
        </div>
      ) : agents === null ? (
        <p role="status" className="break-words px-4 py-8 text-center text-[13px] leading-6 text-muted-foreground">
          {t("settings.agents.loading")}
        </p>
      ) : loadError ? (
        <div role="alert" className="rounded-[12px] border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
          {t("settings.agents.loadError")}
          <button type="button" onClick={load} className="ms-3 underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : (
        <div className="rs-section-stack">
          {!canSave ? (
            <div
              data-testid="agent-settings-not-supported"
              className="flex items-start gap-2 rounded-[12px] border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] leading-6 text-warning"
            >
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{t("settings.agents.notSupported")}</span>
            </div>
          ) : null}

          {[
            ["assistant", "settings.agents.storeAssistant"],
            ["reply", "settings.agents.replyAgent"],
          ].filter(([key]) => key === page).map(([key, labelKey]) => {
            const agent = agentByKind(agents ?? [], AGENT_KINDS[key]);
            return (
              <AgentGroup
                key={key}
                groupKey={key}
                labelKey={labelKey}
                agent={agent}
                voices={voices}
                voicesFromServer={voicesFromServer}
                canSave={canSave}
                dirty={agentDirty(agent?.id)}
                onSaveSection={saveSectionFor}
                onDirtyChange={reportDirty}
              />
            );
          })}

          {/* Tenant-wide, not per-agent: its own page. */}
          {page === "shared" ? (
            <>
              <DialectCard />
              <KnowledgeSection />
              <RecordingSection onDirtyChange={reportDirty} />
              <ConsoleSection agents={agents ?? []} onAgentsChange={load} />
              <AdvancedSection />
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}
