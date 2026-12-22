/**
 * Agent Settings — one function, one page (HAMED 2026-12-16, no clutter):
 * /settings/agents is the hub; each agent (assistant, reply) and each
 * tenant-wide function (language, knowledge, recording, console,
 * advanced) has its own page, so no page stacks both agents and every
 * shared block. Old stacked-page anchors (#customer-agent,
 * #analytics-agent, #approvals) redirect to their function's page.
 *
 * Saving is verified, not assumed: after a PATCH the page re-reads the
 * agent and checks the fields it sent came back. Saving is not
 * publishing: the runtime executes the PUBLISHED version, so each
 * agent page carries its own Publish bar, disabled while its edits are
 * unsaved. Dirtiness is reported per agent per section; any dirty
 * section guards the tab from closing/reloading.
 */

import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { TriangleAlert } from "lucide-react";
import SettingsSubNav, { guardUnsavedNavigation } from "@/components/settings/redesign/SettingsSubNav";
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

/** The agent area's function pages: one function, one page. */
export const AGENT_PAGES = [
  { page: "hub", to: "/settings/agents", labelKey: "rd.agents.nav.hub", fallback: "الوكلاء" },
  { page: "assistant", to: "/settings/agents/assistant", labelKey: "settings.agents.storeAssistant", fallback: "مساعد المتجر" },
  { page: "reply", to: "/settings/agents/reply", labelKey: "settings.agents.replyAgent", fallback: "وكيل الرد" },
  { page: "language", to: "/settings/agents/language", labelKey: "rd.agents.nav.language", fallback: "لغة الوكيل ولهجته" },
  { page: "knowledge", to: "/settings/agents/knowledge", labelKey: "rd.agents.nav.knowledge", fallback: "معرفة الوكيل" },
  { page: "recording", to: "/settings/agents/recording", labelKey: "rd.agents.nav.recording", fallback: "الاحتفاظ بنصوص المكالمات" },
  { page: "console", to: "/settings/agents/console", labelKey: "rd.agents.nav.console", fallback: "التشغيل والموافقات" },
  { page: "advanced", to: "/settings/agents/advanced", labelKey: "rd.agents.nav.advanced", fallback: "إعدادات متقدمة" },
  { page: "shared", to: "/settings/agents/shared", labelKey: "settings.agents.shared", fallback: "المعرفة والإعدادات المشتركة" },
];

const AGENT_PAGE_DESCS = {
  hub: ["rd.agents.hubDesc", "اختر الوكيل أو الوظيفة التي تريد إعدادها. لكل وظيفة صفحة مستقلة."],
  assistant: ["rd.agents.assistantDesc", "مساعدك داخل المتجر: الهوية والشخصية والصوت والذاكرة والسلوك والقنوات وحدود التكلفة."],
  reply: ["rd.agents.replyDesc", "الوكيل الذي يرد على العملاء: الهوية والشخصية والصوت والذاكرة والسلوك والقنوات وحدود التكلفة."],
  language: ["rd.agents.languageDesc", "لغة الرد ولهجته للوكيلين معًا."],
  knowledge: ["rd.agents.knowledgeDesc", "النصوص التي يعتمد عليها الوكيل في ردوده."],
  recording: ["rd.agents.recordingDesc", "مدة الاحتفاظ بنصوص المكالمات الصوتية."],
  console: ["rd.agents.consoleDesc", "تشغيل الوكيلين وإيقافهما، والموافقات المنتظرة، واستهلاك الذكاء الاصطناعي."],
  advanced: ["rd.agents.advancedDesc", "إعدادات إضافية للوكيلين."],
  shared: ["settings.agents.sharedDesc", "اللهجة وقاعدة المعرفة والاحتفاظ بنصوص المكالمات ووحدة التحكم والإعدادات المتقدمة للوكيلين معًا."],
};

/** Old stacked-page anchors land on their function's own page. */
const HASH_PAGES = {
  "#customer-agent": "/settings/agents/reply#customer-agent",
  "#analytics-agent": "/settings/agents/assistant#analytics-agent",
  "#approvals": "/settings/agents/console#approvals",
};

export default function AgentSettings({ page: pageProp = "hub" }) {
  const page = pageProp === "index" ? "hub" : pageProp;
  const t = useT();
  const navigate = useNavigate();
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

  React.useEffect(() => {
    load();
  }, [load]);

  // Old deep links into the stacked page go to the function's own page;
  // on that page the anchor scrolls to its section once agents render.
  React.useEffect(() => {
    const target = HASH_PAGES[window.location.hash];
    if (page === "hub" && target) navigate(target, { replace: true });
  }, [page, navigate]);
  React.useEffect(() => {
    if (agents === null) return;
    if (!["#analytics-agent", "#customer-agent", "#approvals"].includes(window.location.hash)) return;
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

  const current = AGENT_PAGES.find((item) => item.page === page) || AGENT_PAGES[0];
  // Only the agent editors and the console read the agents list. The hub
  // and the tenant-wide function pages are independent: an agents-load
  // failure must not blank language/knowledge/recording/advanced.
  const needsAgents = ["assistant", "reply", "console"].includes(current.page);
  const [descKey, descFallback] = AGENT_PAGE_DESCS[current.page];
  const agentFor = (key) => agentByKind(agents ?? [], AGENT_KINDS[key]);

  return (
    <div data-testid="agent-settings" data-page={current.page} className="rs-page w-full">
      <div className="rs-page-head">
        <h1>{current.page === "hub" ? t("settings.redesign.nav.agent") : t(current.labelKey, current.fallback)}</h1>
        <p className="rs-page-subtitle">
          {t(descKey, descFallback)}{" "}
          {current.page === "assistant" || current.page === "reply"
            ? t("rd.agents.savePublishNote", "الحفظ مسودة، والنشر وحده يجعل التغيير يعمل لدى العملاء.")
            : null}
        </p>
      </div>

      {current.page !== "hub" ? (
        <div className="my-4">
          <SettingsSubNav
            current={current.to}
            onNavigate={(event) => guardUnsavedNavigation(event, anyDirty, t)}
            items={AGENT_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
          />
        </div>
      ) : null}

      {needsAgents && agents === null ? (
        <p role="status" className="break-words px-4 py-8 text-center text-[13px] leading-6 text-muted-foreground">
          {t("settings.agents.loading")}
        </p>
      ) : needsAgents && loadError ? (
        <div role="alert" className="rounded-[12px] border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
          {t("settings.agents.loadError")}
          <button type="button" onClick={load} className="ms-3 underline">
            {t("common.retry", "إعادة المحاولة")}
          </button>
        </div>
      ) : (
        <div className="rs-section-stack">
          {!canSave && (current.page === "assistant" || current.page === "reply") ? (
            <div
              data-testid="agent-settings-not-supported"
              className="flex items-start gap-2 rounded-[12px] border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] leading-6 text-warning"
            >
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{t("settings.agents.notSupported")}</span>
            </div>
          ) : null}

          {current.page === "hub" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {AGENT_PAGES.slice(1).map((item) => {
                const [itemDescKey, itemDescFallback] = AGENT_PAGE_DESCS[item.page];
                const agent =
                  item.page === "assistant" || item.page === "reply" ? agentFor(item.page) : null;
                return (
                  <Link
                    key={item.page}
                    to={item.to}
                    data-testid={`agent-hub-${item.page}`}
                    className="block rounded-[12px] border border-border bg-[var(--st-surface)] px-4 py-4 transition-colors hover:bg-muted/40"
                  >
                    <span className="flex items-center gap-2 text-[15px] font-semibold">
                      {t(item.labelKey, item.fallback)}
                      {agent?.name ? (
                        <span className="rounded-full bg-muted px-2 py-0.5 text-[12px] font-medium text-muted-foreground">
                          {agent.name}
                        </span>
                      ) : null}
                    </span>
                    <span className="mt-1 block text-[13px] leading-relaxed text-muted-foreground">
                      {t(itemDescKey, itemDescFallback)}
                    </span>
                  </Link>
                );
              })}
            </div>
          ) : null}

          {current.page === "assistant" || current.page === "reply" ? (
            <AgentGroup
              groupKey={current.page}
              labelKey={current.labelKey}
              agent={agentFor(current.page)}
              voices={voices}
              voicesFromServer={voicesFromServer}
              canSave={canSave}
              dirty={agentDirty(agentFor(current.page)?.id)}
              onSaveSection={saveSectionFor}
              onDirtyChange={reportDirty}
            />
          ) : null}

          {current.page === "language" ? <DialectCard /> : null}
          {current.page === "knowledge" ? <KnowledgeSection /> : null}
          {current.page === "recording" ? <RecordingSection onDirtyChange={reportDirty} /> : null}
          {current.page === "console" ? (
            <ConsoleSection agents={agents ?? []} onAgentsChange={load} />
          ) : null}
          {current.page === "advanced" ? <AdvancedSection /> : null}
          {current.page === "shared" ? (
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
