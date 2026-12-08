/** Agent Settings — one page for both agents, in the order the owner thinks in:
 *  Identity → Personality → Voice → Memory → Behaviour & limits → Channels/tools
 *  → Customer agent → Analytics agent → Cost caps → Recording & retention, with developer diagnostics in a bottom "Advanced (developer)" collapsible.
 *
 *  The customer agent's seven settings (`customer_agent.*`) and the analytics
 *  agent's four settings (`analytics_agent.*`) live here too, not on the AI
 *  console: the nine /settings/ai/:page governance views are gone (2026-12-07
 *  merge — one screen, one title: "الذكاء الاصطناعي والوكلاء"), so the same
 *  assistant is never edited in two places.
 *
 *  Recording mode and transcript retention (`voice.recording_mode`,
 *  `voice.transcript_retention_days`) live here too: tenant-level policy, saved
 *  through the settings API, not the agent PATCH.
 *
 *  This beats the old scatter (memory + response speed on the chat page, a
 *  read-only AI console, nine governance pages that looped back to a console with
 *  no editor): the owner never hunts across pages, and voice sits on the same
 *  page as personality instead of in a separate tab.
 *
 *  This page links back to the AI console at the bottom; the console itself
 *  (/settings/ai) stays as the AI module's screen.
 *
 *  Saving is verified, not assumed: after a PATCH the page re-reads the agent
 *  and checks the fields it sent came back. If the server ever stops carrying
 *  the new agent-config fields, the page says so up top and the Save buttons
 *  stay disabled, instead of pretending a save persisted.
 *
 *  Saving is not publishing: the runtime executes the PUBLISHED version, not
 *  the live row, so a saved edit changes nothing until the owner publishes
 *  it — the Publish bar above the sections does that, and stays disabled
 *  while edits are unsaved (publishing would snapshot the pre-edit row).
 *
 *  Unsaved work is visible, not silent: each section reports its dirtiness
 *  (draft ≠ last-saved server row) up to this page, which dots the dirty
 *  section and its tab — and guards the tab from closing or reloading while
 *  any section on either tab is dirty, because a tab switch keeps drafts but
 *  an unload still loses them.
 */

import React from "react";
import { Link } from "react-router-dom";
import { Sparkles, TriangleAlert } from "lucide-react";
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

export default function AgentSettings() {
  const t = useT();
  const [agents, setAgents] = React.useState(null);
  const [loadError, setLoadError] = React.useState("");
  const [voices, setVoices] = React.useState([]);
  const [voicesFromServer, setVoicesFromServer] = React.useState(false);
  const [tab, setTab] = React.useState("assistant");
  // Dirtiness per agent per section, reported up by the sections
  // (useAgentDraft): { [agentId]: { [section]: boolean } }. Keyed by section
  // so one section reporting clean cannot clear another's dirty flag.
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

  // A tab switch keeps drafts, an unload does not: warn while anything is
  // unsaved on either tab.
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

  // Deep link from the AI console (/settings/ai): #analytics-agent scrolls
  // to the analytics section instead of landing at the top of the page.
  // The sections render only once the agents load, so this waits for them.
  React.useEffect(() => {
    if (agents === null) return;
    if (window.location.hash === "#customer-agent") setTab("reply");
    if (!["#analytics-agent", "#customer-agent"].includes(window.location.hash)) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, [agents]);

  const canSave = agents !== null && supportsAgentConfig(agents);
  const agent = agentByKind(agents ?? [], AGENT_KINDS[tab]);

  // Publishing, per agent: saved is not live until published, so the page
  // carries its own Publish button (the runtime executes the published
  // version, not the live row). The published version is remembered per
  // agent id so a tab switch keeps it; the error is cleared on every
  // attempt and on every tab switch, so a stale failure never follows the
  // owner onto the other agent. The bar also shows which version is live
  // and what the saved row changed since — read from
  // GET /ai/agents/{id}/versions whenever the agent changes, and refreshed
  // after a publish. A failed versions load is shown as a failure, never
  // as "never published".
  const [publishing, setPublishing] = React.useState(false);
  const [publishError, setPublishError] = React.useState("");
  const [versionsError, setVersionsError] = React.useState("");
  const [publishedByAgent, setPublishedByAgent] = React.useState({});
  const [publishedLoadedByAgent, setPublishedLoadedByAgent] = React.useState({});
  React.useEffect(() => {
    setPublishError("");
    setVersionsError("");
  }, [tab]);
  React.useEffect(() => {
    if (!agent?.id) return undefined;
    let alive = true;
    loadPublishedVersions(api, agent)
      .then((rows) => {
        if (!alive) return;
        setPublishedByAgent((cur) => ({ ...cur, [agent.id]: latestPublishedVersion(rows) }));
        setPublishedLoadedByAgent((cur) => ({ ...cur, [agent.id]: true }));
      })
      .catch((err) => {
        if (!alive) return;
        setVersionsError(err?.message || "");
        setPublishedLoadedByAgent((cur) => ({ ...cur, [agent.id]: true }));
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
      setPublishedByAgent((cur) => ({ ...cur, [agent.id]: version ?? null }));
      setPublishedLoadedByAgent((cur) => ({ ...cur, [agent.id]: true }));
    } catch (err) {
      setPublishError(err?.message || "");
    } finally {
      setPublishing(false);
    }
  }, [agent, publishing]);

  const saveSection = async (body) => {
    if (!agent) throw new Error(t("agentSettings.noAgent"));
    const updated = await patchAgent(api, agent, body);
    // Verify the server stored what was sent: re-read the agent and compare.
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

  return (
    <div data-testid="agent-settings" className="mx-auto w-full max-w-[1180px] space-y-4 pb-10">
      <header>
        <Link to="/settings/account" data-testid="agents-back-to-settings" className="mb-2 inline-block text-[12.5px] font-medium text-primary hover:underline">
          ← {t("rd.agents.backToSettings", "Back to settings")}
        </Link>
        <h1 className="flex items-center gap-2 text-[19px] font-semibold">
          <Sparkles className="h-5 w-5 text-primary" />
          {t("settings.nav.aiAgents")}
        </h1>
        <p className="mt-1 text-[13px] leading-6 text-muted-foreground">{t("settings.agents.desc")} {t("agentSettings.instantSave")}</p>
      </header>

      {agents === null ? (
        <p role="status" className="break-words px-4 py-8 text-center text-[13px] leading-6 text-muted-foreground">
          {t("settings.agents.loading")}
        </p>
      ) : loadError ? (
        <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
          {t("settings.agents.loadError")}
          <button type="button" onClick={load} className="ms-3 underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : (
        <>
          {!canSave ? (
            <div
              data-testid="agent-settings-not-supported"
              className="flex items-start gap-2 rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] leading-6 text-warning"
            >
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{t("settings.agents.notSupported")}</span>
            </div>
          ) : null}

          {/* Two plain toggle buttons, not a tab pattern: the page has no
              tabpanel and no arrow-key navigation, so role="tab" promised an
              interaction that was not there. aria-pressed says what they do. */}
          <div role="group" aria-label={t("settings.nav.aiAgents")} className="flex gap-1 rounded-xl border border-border bg-surface/60 p-1">
            {[
              ["assistant", "settings.agents.storeAssistant"],
              ["reply", "settings.agents.replyAgent"],
            ].map(([key, labelKey]) => {
              const tabAgent = agentByKind(agents ?? [], AGENT_KINDS[key]);
              const tabDirty = agentDirty(tabAgent?.id);
              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={tab === key}
                  onClick={() => setTab(key)}
                  className={`flex-1 rounded-lg px-3 py-2 text-[13.5px] font-medium transition-colors ${
                    tab === key ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t(labelKey)}
                  {tabDirty ? (
                    <span data-testid={`tab-dirty-${key}`} className="ms-1 inline-flex items-center">
                      <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-warning" />
                      <span className="sr-only">{t("agentSettings.unsaved")}</span>
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="grid items-start gap-5 lg:grid-cols-[150px_minmax(0,1fr)]">
            {/* Section rail (settings v2): ~150px, sticky on desktop,
                horizontal chips on mobile — never a horizontal page scroll. */}
            <nav
              data-testid="agent-section-rail"
              aria-label={t("settings.nav.aiAgents")}
              className="flex gap-1 overflow-x-auto pb-1 lg:sticky lg:top-24 lg:flex-col lg:overflow-visible lg:pb-0"
            >
              {[
                ["agent-identity", "agentSettings.sections.identity"],
                ["agent-personality", "agentSettings.sections.personality"],
                ["agent-voice", "agentSettings.sections.voice"],
                ["agent-memory", "agentSettings.sections.memory"],
                ["agent-behaviour", "agentSettings.sections.behaviour"],
                ["agent-channels", "agentSettings.sections.channels"],
                ["agent-dialect", "agentSettings.sections.dialect"],
                ["agent-knowledge", "agentSettings.sections.knowledge"],
                ["agent-recording", "agentSettings.sections.recording"],
                tab === "reply"
                  ? ["customer-agent", "agentSettings.customer.title"]
                  : ["analytics-agent", "agentSettings.analytics.title"],
                ["agent-costs", "agentSettings.sections.costs"],
                ["agent-console", "agentSettings.sections.console"],
                ["agent-advanced", "agentSettings.sections.advanced"],
              ].map(([anchor, labelKey]) => (
                <a
                  key={anchor}
                  href={`#${anchor}`}
                  className="shrink-0 rounded-lg px-2.5 py-1.5 text-[12.5px] font-medium text-muted-foreground hover:bg-surface hover:text-foreground"
                >
                  {t(labelKey)}
                </a>
              ))}
            </nav>
            <div className="min-w-0 space-y-4">
          {!agent ? (
            <>
              <div className="rounded-xl border border-border bg-card p-6 text-center shadow-sm">
                <p className="text-[13.5px] font-medium">{t("settings.agents.missingAgent")}</p>
                <p className="mt-1 text-[12.5px] text-muted-foreground">{t("settings.agents.missingAgentHint")}</p>
              </div>
              <ConsoleSection agents={agents ?? []} onAgentsChange={load} />
            </>
          ) : (
            <>
              <PublishBar
                dirty={agentDirty(agent?.id)}
                publishing={publishing}
                published={publishedByAgent[agent?.id] ?? null}
                publishedChanges={diffAgentVsVersion(agent, publishedByAgent[agent?.id] ?? null)}
                publishError={publishError}
                versionsError={versionsError}
                versionsLoaded={publishedLoadedByAgent[agent?.id] ?? false}
                onPublish={publish}
              />
              <IdentitySection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={reportDirty} />
              <PersonalitySection
                agent={agent}
                // The EFFECTIVE voice, not the raw id: an agent with no voice
                // set speaks with the default (marin), and the personality
                // note follows that. voicesLoaded gates the note so it never
                // flashes "unknown" for a frame while the list loads.
                voice={voiceById(voices, agent?.voice_id || DEFAULT_VOICE_ID)}
                voicesLoaded={voices.length > 0}
                canSave={canSave}
                onSave={saveSection}
                onDirtyChange={reportDirty}
              />
              <VoiceSection agent={agent} voices={voices} voicesFromServer={voicesFromServer} canSave={canSave} onSave={saveSection} onDirtyChange={reportDirty} />
              <MemorySection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={reportDirty} />
              <BehaviourSection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={reportDirty} />
              <ChannelsSection agent={agent} canSave={canSave} onSave={saveSection} onDirtyChange={reportDirty} />
              {/* Tenant-wide, not per-agent: dialect (moved from /settings/ai)
                  and knowledge sit on both tabs as the same blocks. */}
              <DialectCard />
              <KnowledgeSection />
              {/* G9: tenant-level, not per-agent — the same block on both tabs. It
                  saves through the settings API, not the agent PATCH, so it is not
                  gated by canSave. */}
              <RecordingSection onDirtyChange={reportDirty} />
              {tab === "reply" ? (
                <CustomerAgentSection onDirtyChange={reportDirty} />
              ) : (
                <AnalyticsAgentSection onDirtyChange={reportDirty} />
              )}
              <CostCapsSection agent={agent} onDirtyChange={reportDirty} />
              <ConsoleSection agents={agents ?? []} onAgentsChange={load} />
              <AdvancedSection />
            </>
          )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
