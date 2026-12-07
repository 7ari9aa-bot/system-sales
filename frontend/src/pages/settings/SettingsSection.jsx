/** One page of the Settings Center, rendered from the registry.
 *
 * The map (docs/settings/center-map.md) gives every key exactly ONE canonical home: a section
 * and a page. This component asks the server for the keys whose home is `section/page`, so a
 * page shows only the controls it owns — nothing borrowed from a neighbouring page, and no
 * control that edits a key living somewhere else.
 *
 * What every page gets for free, because the anatomy in the map asks for it on all of them:
 *   - one line saying what the page configures;
 *   - controls grouped by the registry domain that owns them;
 *   - the effective value AND its source, and whether it is inherited or overridden;
 *   - a warning when the page holds high-impact keys;
 *   - validation and preview from the server, not a client guess;
 *   - direct save for ordinary keys, a change request for approval-required ones;
 *   - the "not active yet" mark on any key no code reads.
 */
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { toast } from "@/components/ui/use-toast";
import { api } from "@/lib/api";
import SettingsShell, { SettingCard } from "@/components/settings/SettingsShell";
import { SettingField } from "@/components/settings/SettingField";
import { SaveBar, EmptyState } from "@/components/settings/ui";
import StorePolicyEditor from "@/components/settings/StorePolicyEditor";
import BranchesPanel from "@/components/settings/BranchesPanel";
import ApparelOptionsPanel from "@/components/settings/ApparelOptionsPanel";
import CategoriesPanel from "@/components/settings/CategoriesPanel";
import ReturnWindowPanel from "@/components/settings/ReturnWindowPanel";
import { MetricsPanel, OverviewPanel, ReportsPanel } from "@/components/settings/AnalyticsPanels";
import ExecutionsPanel from "@/components/settings/AutomationPanels";
import ChannelLinkCard from "@/components/settings/NotificationPanels";
import NotificationCenterSettings from "@/components/settings/NotificationCenterSettings";
import { GenericListPanel, KeyValuePanel, StaticNotePanel } from "@/components/settings/DataPanels";
import InventoryRecordsPanel from "@/components/settings/InventoryRecordsPanel";
import WarehousesSettings from "@/components/settings/WarehousesSettings";
import ManagerPinCard from "@/components/settings/ManagerPinCard";
import SizeChartsPanel from "@/components/settings/SizeChartsPanel";
import WhatsAppTemplateBuilder from "@/components/settings/WhatsAppTemplateBuilder";
import DevicesSection from "@/pages/settings/pos/DevicesSection";
import PriceListsPanel from "@/components/settings/PriceListsPanel";
import DiscountRulesPanel from "@/components/settings/DiscountRulesPanel";
import EtaConnectionPanel from "@/components/settings/EtaConnectionPanel";
import EtaIdentityPanel from "@/components/settings/EtaIdentityPanel";
import EtaReceiptsPanel from "@/components/settings/EtaReceiptsPanel";
import {
  EscalationSection,
  SupportHoursLink,
} from "@/components/settings/CustomerSupportPanels";
import {
  BranchDataPanel,
  BranchHoursPanel,
  BranchScopesPanel,
  BranchStaffPanel,
} from "@/components/settings/BranchPanels";
import DepositPolicySettings from "@/components/settings/DepositPolicySettings";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import {
  InvoicesPanel,
  PlanUsagePanel,
  SubscriptionPanel,
} from "@/components/settings/BillingPanels";
import {
  ConnectedAppsPanel,
  DeveloperEnvironmentPanel,
  RateLimitsPanel,
  WebhooksPanel,
} from "@/components/settings/DeveloperPanels";
import {
  SecurityPosturePanel,
  SensitiveSettingsPanel,
  SettingsRestorePanel,
} from "@/components/settings/SecurityPanels";
import { useSettings } from "@/components/settings/useSettings";
import { pageLink, sectionPages } from "@/components/settings/settingsManifest";
import { ModuleLinkPage, ModuleRecordsNote } from "@/components/settings/ModuleLinkPage";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import ScopeSelector from "@/components/settings/ScopeSelector";
import PreviewPanel from "@/components/settings/PreviewPanel";
import { Badge } from "@/components/dashboard/ui";
import { SettingsNotice } from "@/components/settings/ui";

/** Human names for the registry domains a page may group its keys by. */
const DOMAIN_LABELS_AR = {
  business: "بيانات النشاط",
  organization: "المؤسسة",
  capability: "قدرات النشاط",
  branch: "الفروع",
  catalog: "الكتالوج",
  pos: "نقطة البيع",
  print: "الطباعة والمستندات",
  einvoice: "الفاتورة الإلكترونية",
  inventory: "المخزون",
  purchasing: "المشتريات",
  orders: "الطلبات",
  notifications: "الإشعارات",
  customer_agent: "وكيل العملاء",
  analytics_agent: "وكيل التحليلات",
  team: "الفريق",
  security: "الأمان",
  billing: "الفوترة",
  imports: "الاستيراد",
};

const DOMAIN_LABELS_EN = {
  business: "Business facts",
  organization: "Organisation",
  capability: "What the business can do",
  branch: "Branches",
  catalog: "Catalog",
  pos: "Point of sale",
  print: "Print & documents",
  einvoice: "E-invoice",
  inventory: "Inventory",
  purchasing: "Purchasing",
  orders: "Orders",
  notifications: "Notifications",
  customer_agent: "Customer agent",
  analytics_agent: "Analytics agent",
  team: "Team",
  security: "Security",
  billing: "Billing",
  imports: "Imports",
};

/** Pages that also publish store policies — the promises the customer agent answers from.
 *
 * A policy is not a registry key: it is a knowledge item the agent quotes. It still has exactly
 * one home, and that home is here. `business-policies` also carries the deposit rules, which are
 * the same kind of promise (what the shop asks for before it will hold an order).
 */
const POLICY_KEYS_BY_PAGE = {
  "store/working-hours": ["hours"],
  "store/business-policies": ["exchange", "return", "warranty", "cancellation", "shipping", "ordering"],
};

/** Pages whose body is a panel over real records rather than a list of registry keys. */
const PANEL_PAGES = new Set([
  "locations/all-branches",
  "locations/branch-data",
  "locations/branch-hours",
  "locations/branch-staff",
  "locations/operating-scopes",
  // Section 11: the customer relationship. These pages carry records or link to a policy that
  // already has a home, so none of them may show "this page has no settings yet".
  "customers/customer-data",
  "customers/customer-records",
  "customers/customer-segments",
  "customers/inbox",
  "customers/conversation-routing",
  "customers/reply-templates",
  "customers/support-hours",
  "customers/escalation-to-human",
  "sales/price-lists",
  "sales/discounts-and-offers",
  // Section 21 (ETA): the identity page edits the business_profiles row, not registry
  // keys, and the receipts page reads the merchant receipt endpoints — neither holds
  // registry keys of its own, so neither may show "this page has no settings yet".
  "einvoice/identity",
  "einvoice/receipts",
  // Section 13: every page here reads the AI module's own rows (agents, knowledge, provider
  // policies, evaluations) rather than inventing a switch the runtime does not read.
  "ai/agent-management",
  "ai/customer-agent",
  "ai/analytics-agent",
  "ai/knowledge-sources",
  "ai/models-and-routing",
  "ai/tools-and-permissions",
  "ai/policies-and-safety",
  "ai/testing-and-evaluation",
  "ai/versions-and-publishing",
  // Section 14: dashboards, metrics and reports read the analytics module's own read models.
  "analytics/dashboards",
  "analytics/metrics-and-indicators",
  "analytics/reports",
  // Section 15: the automation engine keeps workflows, versions and executions. A "rule" here is a
  // workflow with a trigger event, so the pages read the engine rather than inventing a rule table.
  "automation/rules",
  "automation/workflows",
  "automation/triggers-and-events",
  "automation/execution-attempts",
  // Section 16: the three registry pages (channels, rules, quiet hours) render one merged
  // panel — NotificationCenterSettings, channel first, then event, then when — instead of
  // three tabs of the same seven keys. Recipients and templates are not this section's to
  // edit: a person's own preferences live in section 01 and the templates in section 11,
  // so both pages say so and link there rather than growing a second editor.
  "notifications/notification-channels",
  "notifications/notification-rules",
  "notifications/alerts-and-escalation",
  "notifications/recipients",
  "notifications/message-templates",
  // Section 17: every page here reads a module that already owns the record (imports, privacy,
  // retention), or says plainly which engine does not exist yet rather than showing an editor
  // that would write rows nothing reads. Export is gone entirely (the page was removed
  // in Phase 1, D9; the panel followed in phase 6): it promised a download no engine
  // produces, so there is no tab and no panel for it.
  "data/import",
  "data/retention",
  "data/data-privacy",
  "data/data-deletion",
  // Section 18: every page here reads a trail or a posture the backend already keeps
  // (audit logs, settings history, change requests, the security keys) rather than a new
  // switch. The restore page drives the tenant-wide snapshot restore that already exists.
  "security/session-control",
  "security/audit-log",
  "security/settings-change-log",
  "security/approval-requests",
  "security/sensitive-settings",
  "security/emergency-procedures",
  // Section 19: the plan, its metering and its invoices are rows the billing module owns,
  // and billing-details points at the legal identity that already lives in section 04.
  "billing/current-plan",
  "billing/usage",
  "billing/invoices",
  "billing/billing-details",
  // Section 20: webhooks, the delivery log and the request ceilings are rows/config the
  // platform already keeps; connected-apps links to section 12 rather than listing them twice.
  "developers/webhooks",
  "developers/connected-apps",
  "developers/rate-limits",
  "developers/api-logs",
  "developers/developer-environment",
  // W4 phase 2: panel pages with no registry keys of their own. The devices
  // screen, the warehouse editor and the category list are the page — the
  // generic "no settings on this page yet" notice must not sit above them.
  "pos/registers-and-devices",
  "inventory/warehouses",
  "catalog/categories",
]);

/**
 * The scopes a page may offer, read from the definitions themselves.
 *
 * This used to be a hand-written set of DOMAIN names (`business`, `organization`, `branch`,
 * `pos`, `print`, `orders`) answering "is a scope picker worth showing". Two things were wrong
 * with it. It went stale the moment the registry gave a key a scope the list did not name — the
 * inventory keys that may live on a WAREHOUSE and the purchasing keys that may live on a BRANCH
 * were scoped in the engine and the picker never appeared, so the only reachable home was the
 * workspace. And a domain is not a scope: the registry's own `SettingDefOut.scopes` is the
 * answer, so the page now asks the definitions instead of guessing from their domain.
 */
const TENANT_ONLY_SCOPES = new Set(["tenant", "user"]);

function scopesOfferedBy(defs) {
  const offered = new Set();
  for (const def of defs || []) {
    for (const scope of def.scopes || []) {
      if (!TENANT_ONLY_SCOPES.has(scope)) offered.add(scope);
    }
  }
  return [...offered].sort();
}

/**
 * The toast title for a save outcome, or null when there is nothing to announce.
 *
 * The page already shows the outcome as an inline banner, but it sits below the tabs
 * and reads as page furniture — a shop owner who pressed Save in the header missed it
 * entirely on the brand-identity page. The toast is the confirmation that cannot be
 * missed. Pure so the mapping is testable without a browser.
 */
export function saveToastForNotice(notice, isAr) {
  switch (notice) {
    case "saved":
      return isAr ? "تم الحفظ" : "Saved";
    case "saved_with_pending":
      return isAr ? "تم الحفظ — والباقي بانتظار الموافقة" : "Saved — the rest awaits approval";
    case "saved_request_failed":
      return isAr ? "تم الحفظ — وتعذّر إرسال طلب التغيير" : "Saved — the change request failed";
    case "change_request_submitted":
      return isAr ? "تم إرسال طلب التغيير" : "Change request submitted";
    default:
      return null;
  }
}

export default function SettingsSection({ section }) {
  const { page } = useParams();
  // G7: the analytics agent's four settings are edited in the one agent
  // section (/settings/agents) — this Center tab is a handover card, not a
  // second editor, so the registry editor and its count stay off this page.
  const isAnalyticsAgentHandover = `${section}/${page}` === "ai/analytics-agent";
  // Section 16, merged (G6, phase 6): channels, rules and quiet hours are one
  // panel — NotificationCenterSettings below, channel first, then event, then
  // when. The generic registry editor above it rendered the same keys a second
  // time (each tab's own 2–3 keys in a "Notifications" card beside the panel's
  // own cards), so the editor, its count badge and its scope picker stay off
  // these three tabs. The panel reads tenant scope only, so the picker — driven
  // by the suppressed editor's defs — would offer a scope nothing obeys.
  const isNotificationCenterPage = [
    "notifications/notification-channels",
    "notifications/notification-rules",
    "notifications/alerts-and-escalation",
  ].includes(`${section}/${page}`);
  const { lang } = useI18n();
  const t = useT();
  const isAr = lang === "ar";

  const [scope, setScope] = useState("tenant");
  const [scopeId, setScopeId] = useState(null);

  const s = useSettings({ section, page, scope, scopeId });
  const domainLabels = isAr ? DOMAIN_LABELS_AR : DOMAIN_LABELS_EN;

  const domains = useMemo(() => Object.keys(s.grouped).sort(), [s.grouped]);
  const highImpact = useMemo(
    () => (s.defs || []).filter((d) => d.impact_level === "high"),
    [s.defs],
  );
  const offeredScopes = useMemo(() => scopesOfferedBy(s.defs), [s.defs]);
  const scoped = offeredScopes.length > 0;

  // The tab strip and the page's own title come from the manifest, never from a second list
  // kept here: a page added to the map appears as a tab in the same commit, and a page the map
  // marks pending has no tab to land on an empty screen.
  // A save the server will refuse must not look available. `canWrite` is the same grant the
  // fields read, so a manager sees the values, sees that they are read-only, and the Save
  // button is not offered at all instead of failing after the fact.
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;
  const pages = sectionPages(section);
  // A record screen's tab is a short link to the module that owns the rows (see pageLink).
  const moduleHref = pageLink(section, page);
  const currentPage = pages.find((entry) => entry.slug === page);
  const title = currentPage
    ? t(currentPage.labelKey)
    : t(`settings.${section}.pages.${page}.title`, t(`settings.${section}.title`));
  // Brand identity used to promise a logo no endpoint can upload; the dictionary
  // desc was corrected to colour + trade name only, so no override is needed here.
  const desc = t(`settings.${section}.pages.${page}.desc`, t(`settings.${section}.subtitle`));

  const hasApprovalChanges = s.approvalRequiredKeys.length > 0;
  const hasDirectChanges = s.changedEntries.some((e) => !e.needsApproval);
  // The preview panel renders the diff the server just confirmed, so it appears only while the
  // page has unsaved edits — exactly as /settings/all does.
  const showPreview = Boolean(s.preview) && s.dirty;

  // The save confirmation as a toast, not only the inline banner: the banner sits below
  // the tabs and reads as page furniture, so a save on this page looked like nothing
  // happened. The guard keeps a repeated effect from toasting the same outcome twice,
  // and resets when the notice clears so the next save announces again.
  const lastToastedNotice = useRef("");
  useEffect(() => {
    if (!s.notice) {
      lastToastedNotice.current = "";
      return;
    }
    if (s.notice === lastToastedNotice.current) return;
    const title = saveToastForNotice(s.notice, isAr);
    if (!title) return;
    lastToastedNotice.current = s.notice;
    toast({ title, duration: 5000 });
  }, [s.notice, isAr]);

  // A record screen is not configured here. Before this, the Center carried its own copy of the
  // supplier list, the purchase orders, the inbox, the reports and the run log — a second
  // editor for rows another module owns, and always the staler one. The page now says where the
  // rows live and links there, so the Center configures and the module operates.
  if (moduleHref) {
    return (
      <SettingsShell title={title} subtitle={desc}>
        <ModuleLinkPage to={moduleHref} title={title} />
      </SettingsShell>
    );
  }

  if (s.loading) {
    return (
      <SettingsShell title={title} subtitle={desc}>
        <div className="py-8 text-center text-[13px] text-muted-foreground">
          {s.error || t("settings.all.loading")}
        </div>
      </SettingsShell>
    );
  }

  // The save actions live in the sticky save bar at the bottom of the page
  // (Polaris ui-save-bar pattern), not in the header: on a long settings page
  // the header scrolls away and the Save button with it. Same buttons, same
  // handlers, same labels — only the place changed.
  return (
    <SettingsShell title={title} subtitle={desc}>
      {!mayWrite && (
        <p className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-[12.5px] text-muted-foreground">
          {t("settings.access.readOnly")}
        </p>
      )}
      {pages.length > 1 && (
        <nav className="flex flex-wrap items-center gap-1 border-b border-border pb-2">
          {pages.map((entry) => {
            const active = entry.slug === page;
            return (
              <Link
                key={entry.slug}
                to={`/settings/${section}/${entry.slug}`}
                role="tab"
                aria-selected={active}
                aria-current={active ? "page" : undefined}
                className={
                  active
                    ? "rounded-md bg-primary/10 px-2.5 py-1.5 text-[12.5px] font-medium text-primary"
                    : "rounded-md px-2.5 py-1.5 text-[12.5px] text-muted-foreground hover:bg-muted hover:text-foreground"
                }
              >
                {t(entry.labelKey, entry.slug)}
              </Link>
            );
          })}
        </nav>
      )}

      {scoped && !isNotificationCenterPage && (
        <div className="flex flex-wrap items-center gap-3">
          <ScopeSelector
            scope={scope}
            scopeId={scopeId}
            allowedScopes={offeredScopes}
            onScopeChange={(v) => {
              setScope(v);
              setScopeId(null);
            }}
            onScopeIdChange={setScopeId}
            isAr={isAr}
          />
        </div>
      )}

      {highImpact.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-[12.5px]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <span>{t("settings.store.impact.high")}</span>
        </div>
      )}

      {s.notice && (
        <div className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-[12.5px]">
          {s.notice === "saved"
            ? isAr
              ? "تم الحفظ"
              : "Saved"
            : s.notice === "saved_with_pending"
              ? isAr
                ? "تم حفظ التعديلات المباشرة، والباقي تحوّل إلى طلب تغيير بانتظار الموافقة"
                : "Direct edits saved; the rest became a change request awaiting approval"
              : s.notice === "saved_request_failed"
              ? isAr
                ? "حُفظت التعديلات المباشرة فعلاً، لكن طلب التغيير فشل — القيم لا تزال في الشاشة، أعد إرساله"
                : "The direct edits really were saved; the change request failed. The values are still on screen — try sending it again"
              : s.notice === "change_request_submitted"
                ? isAr
                  ? "تم إرسال طلب التغيير"
                  : "Change request submitted"
                : s.notice}
        </div>
      )}

      {/* A refusal from the server is the one message the owner must not miss: without it a
          rejected save looks like a save that did nothing. The server's own wording is shown,
          because "which permission is missing" is the useful part. */}
      {s.error && <SettingsNotice tone="error">{s.error}</SettingsNotice>}

      {s.conflict && (
        <SettingsNotice tone="warning">{t("settings.section.conflict")}</SettingsNotice>
      )}

      {showPreview && (
        <PreviewPanel changedEntries={s.changedEntries} scope={scope} isAr={isAr} />
      )}

      {domains.length === 0 &&
        !POLICY_KEYS_BY_PAGE[`${section}/${page}`] &&
        !PANEL_PAGES.has(`${section}/${page}`) && (
          <EmptyState title={t("settings.store.empty")} />
        )}

      {/* Section 13: the analytics agent's four settings are edited in the one
          agent section (/settings/agents), so this tab is a handover card to
          the one editor, not a second editor — the registry editor below is
          suppressed for this page only (the store/channels precedent). */}
      {isAnalyticsAgentHandover && (
        <ChannelLinkCard
          titleKey="settings.ai.analyticsAgent.title"
          descKey="settings.ai.analyticsAgent.movedDesc"
          to="/settings/agents#analytics-agent"
          linkKey="settings.ai.analyticsAgent.editLink"
        />
      )}

      {!isAnalyticsAgentHandover &&
        !isNotificationCenterPage &&
        domains.map((domain) => (
          <SettingCard key={domain} title={domainLabels[domain] || domain}>
            {s.grouped[domain].map((defn) => (
              <SettingField
                key={defn.key}
                defn={defn}
                value={s.values[defn.key]}
                onChange={s.setValue}
                isAr={isAr}
                source={s.sources?.[defn.key]}
              />
            ))}
          </SettingCard>
        ))}

      {`${section}/${page}` === "locations/all-branches" && <BranchesPanel />}

      {`${section}/${page}` === "catalog/categories" && <CategoriesPanel />}

      {`${section}/${page}` === "catalog/attributes-and-specs" && <ApparelOptionsPanel />}

      {`${section}/${page}` === "catalog/attributes-and-specs" && <SizeChartsPanel />}

      {`${section}/${page}` === "sales/exchange-and-returns" && <ReturnWindowPanel />}

      {/* A price list and an offer are documents, not switches: the panel lists and edits the
          rows, and the registry keys above it decide whether they are used at all. */}
      {`${section}/${page}` === "sales/price-lists" && <PriceListsPanel />}

      {`${section}/${page}` === "sales/discounts-and-offers" && <DiscountRulesPanel />}

      {/* Section 21 (ETA): the connection page carries the tills and the live status
          beside the two registry switches; the identity page edits the business_profiles
          row; the receipts page reads the merchant receipt endpoints. The invoice-defaults
          page is registry keys only, rendered generically above. */}
      {`${section}/${page}` === "einvoice/connection" && <EtaConnectionPanel />}

      {`${section}/${page}` === "einvoice/identity" && <EtaIdentityPanel />}

      {`${section}/${page}` === "einvoice/receipts" && <EtaReceiptsPanel />}

      {/* Section 11: the customer relationship. These are records the customers, segments and
          conversations modules already own, so each page shows the real rows and says where they
          are created. The two things that ARE policy — support hours and escalation clocks —
          link to their single homes instead of growing a second editor. */}
      {`${section}/${page}` === "customers/customer-data" && (
        <InventoryRecordsPanel
          endpoint="/customers/contact-data-issues"
          titleKey="settings.customers.customerData.title"
          descKey="settings.customers.customerData.desc"
          emptyKey="settings.customers.customerData.empty"
          loadingKey="settings.customers.customerData.loading"
          loadErrorKey="settings.customers.customerData.loadError"
          footerKey="settings.customers.customerData.whereToEdit"
          columns={[
            { key: "name" },
            { key: "phone", kind: "num" },
            { key: "phone_state", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "customers/customer-records" && (
        <InventoryRecordsPanel
          endpoint="/customers"
          titleKey="settings.customers.customerRecords.title"
          descKey="settings.customers.customerRecords.desc"
          emptyKey="settings.customers.customerRecords.empty"
          loadingKey="settings.customers.customerRecords.loading"
          loadErrorKey="settings.customers.customerRecords.loadError"
          footerKey="settings.customers.customerRecords.whereToEdit"
          columns={[
            { key: "name" },
            { key: "phone", kind: "num" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "customers/customer-segments" && (
        <InventoryRecordsPanel
          endpoint="/segments"
          titleKey="settings.customers.segments.title"
          descKey="settings.customers.segments.desc"
          emptyKey="settings.customers.segments.empty"
          loadingKey="settings.customers.segments.loading"
          loadErrorKey="settings.customers.segments.loadError"
          footerKey="settings.customers.segments.whereToEdit"
          columns={[
            { key: "name" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "customers/inbox" && (
        <InventoryRecordsPanel
          endpoint="/conversations"
          titleKey="settings.customers.inbox.title"
          descKey="settings.customers.inbox.desc"
          emptyKey="settings.customers.inbox.empty"
          loadingKey="settings.customers.inbox.loading"
          loadErrorKey="settings.customers.inbox.loadError"
          footerKey="settings.customers.inbox.whereToEdit"
          columns={[
            { key: "channel", kind: "badge" },
            { key: "status", kind: "badge" },
            { key: "unread_count", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "customers/conversation-routing" && (
        <InventoryRecordsPanel
          endpoint="/sla/policies"
          titleKey="settings.customers.routing.title"
          descKey="settings.customers.routing.desc"
          emptyKey="settings.customers.routing.empty"
          loadingKey="settings.customers.routing.loading"
          loadErrorKey="settings.customers.routing.loadError"
          footerKey="settings.customers.routing.whereToEdit"
          columns={[
            { key: "name" },
            { key: "applies_to_channel", kind: "badge" },
            { key: "first_response_minutes", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "customers/reply-templates" && (
        <>
          {/* The builder creates a template and submits it for Meta's review; the list below
              shows what exists and in which state. Both talk to /message-templates. */}
          <WhatsAppTemplateBuilder
            lang={lang}
            onCreate={(payload) => api("/message-templates", { method: "POST", body: payload })}
            onSubmit={(id) => api(`/message-templates/${id}/submit`, { method: "POST" })}
          />
          <InventoryRecordsPanel
            endpoint="/message-templates"
            titleKey="settings.customers.templates.title"
            descKey="settings.customers.templates.desc"
            emptyKey="settings.customers.templates.empty"
            loadingKey="settings.customers.templates.loading"
            loadErrorKey="settings.customers.templates.loadError"
            footerKey="settings.customers.templates.whereToEdit"
            columns={[
              { key: "name" },
              { key: "language", kind: "num" },
              { key: "status", kind: "badge" },
            ]}
          />
        </>
      )}

      {`${section}/${page}` === "customers/support-hours" && <SupportHoursLink />}

      {`${section}/${page}` === "customers/escalation-to-human" && <EscalationSection />}
      {/* Section 16: recipients and templates belong to pages that already own them. A person's
          own notification preferences are section 01 and the reply templates are section 11, so
          these two say where the editor is instead of opening a second one. */}
      {`${section}/${page}` === "notifications/recipients" && (
        <ChannelLinkCard
          titleKey="settings.notifications.recipients.title"
          descKey="settings.notifications.recipients.desc"
          // Was the my-account notifications address — a route that never existed
          // (map D8): the card 404'd. The real personal page is /settings/notifications.
          to="/settings/notifications"
          linkKey="settings.notifications.recipients.link"
        />
      )}
      {`${section}/${page}` === "notifications/message-templates" && (
        <ChannelLinkCard
          titleKey="settings.notifications.templates.title"
          descKey="settings.notifications.templates.desc"
          to="/settings/customers/reply-templates"
          linkKey="settings.notifications.templates.link"
        />
      )}

      {/* Store section: channels are configured once for the workspace (section 12),
          so this tab is a handover card to the one editor, not a second editor. */}
      {`${section}/${page}` === "store/channels" && (
        <ChannelLinkCard
          titleKey="settings.nav.channels"
          descKey="settings.store.channels.desc"
          to="/settings/channels"
          linkKey="settings.store.channels.link"
        />
      )}

      {/* Section 16, merged: channels, rules and quiet hours are one page (G6, phase 6).
          The three tabs all land on it — the panel is the page, not a section of it. */}
      {[
        "notifications/notification-channels",
        "notifications/notification-rules",
        "notifications/alerts-and-escalation",
      ].includes(`${section}/${page}`) && <NotificationCenterSettings />}

      {/* Section 17: data and privacy. Retention is a real setting the retention worker reads;
          imports, consents and data requests are real records with their own lifecycle. Restore
          has no engine yet and says so instead of offering a button that does nothing. Export
          is removed entirely — see the PANEL_PAGES note above. */}
      {`${section}/${page}` === "data/import" && (
        <GenericListPanel
          endpoint="/imports/sessions"
          titleKey="settings.data.import.title"
          descKey="settings.data.import.desc"
          footerKey="settings.data.import.whereToEdit"
          emptyKey="settings.data.import.empty"
        />
      )}

      {`${section}/${page}` === "data/retention" && (
        <KeyValuePanel
          endpoint="/analytics/retention"
          titleKey="settings.data.retention.title"
          descKey="settings.data.retention.desc"
          footerKey="settings.data.retention.whereToEdit"
          emptyKey="settings.data.retention.empty"
        />
      )}

      {/* data/backups-and-restore is served by its own route (`DataSettings`, the offboarding
          screen) and has no tab in this section: merchant backup/restore does not exist, so
          no tab may promise it. /settings/danger forwards to the route. */}

      {`${section}/${page}` === "data/data-privacy" && (
        <GenericListPanel
          endpoint="/privacy/consents"
          titleKey="settings.data.privacy.title"
          descKey="settings.data.privacy.desc"
          footerKey="settings.data.privacy.whereToEdit"
          emptyKey="settings.data.privacy.empty"
        />
      )}

      {`${section}/${page}` === "data/data-deletion" && (
        <GenericListPanel
          endpoint="/privacy/data-requests"
          titleKey="settings.data.deletion.title"
          descKey="settings.data.deletion.desc"
          footerKey="settings.data.deletion.whereToEdit"
          emptyKey="settings.data.deletion.empty"
        />
      )}

      {/* Section 18: security and governance. The posture and the two trails are reads; the
          restore page drives the tenant-wide restore that already exists; approving a change
          request is the Settings Engine's own workflow, not a second one invented here. */}
      {`${section}/${page}` === "security/session-control" && <SecurityPosturePanel />}
      {`${section}/${page}` === "security/audit-log" && (
        <GenericListPanel
          endpoint="/platform/audit-logs"
          titleKey="settings.security.auditLog.title"
          descKey="settings.security.auditLog.desc"
          emptyKey="settings.security.auditLog.empty"
          footerKey="settings.security.auditLog.whereToEdit"
        />
      )}
      {`${section}/${page}` === "security/settings-change-log" && (
        <GenericListPanel
          endpoint="/settings/history"
          titleKey="settings.security.changeLog.title"
          descKey="settings.security.changeLog.desc"
          emptyKey="settings.security.changeLog.empty"
          footerKey="settings.security.changeLog.whereToEdit"
        />
      )}
      {`${section}/${page}` === "security/approval-requests" && (
        <SettingCard
          title={t("settings.security.approvals.title")}
          desc={t("settings.security.approvals.desc")}
        >
          {s.changeRequests.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              {t("settings.security.approvals.empty")}
            </p>
          ) : (
            <ChangeRequestList
              changeRequests={s.changeRequests}
              onApprove={(id) => s.approveChangeRequest(id)}
              onReject={(id) => s.rejectChangeRequest(id)}
              isAr={isAr}
            />
          )}
          <p className="mt-3 border-t border-border pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
            {t("settings.security.approvals.whereToEdit")}
          </p>
        </SettingCard>
      )}
      {`${section}/${page}` === "security/sensitive-settings" && <SensitiveSettingsPanel />}
      {`${section}/${page}` === "security/emergency-procedures" && <SettingsRestorePanel />}

      {/* Section 19: the plan is a subscription row, usage is the number the entitlement gate
          refuses on, and an invoice is a document. None of the three is a switch, so none of
          them is rendered as one; the billing.* keys on current-plan ARE the switches. */}
      {`${section}/${page}` === "billing/current-plan" && <SubscriptionPanel />}
      {`${section}/${page}` === "billing/usage" && <PlanUsagePanel />}
      {`${section}/${page}` === "billing/invoices" && <InvoicesPanel />}
      {`${section}/${page}` === "billing/billing-details" && (
        <StaticNotePanel
          titleKey="settings.billing.billingDetails.title"
          descKey="settings.billing.billingDetails.desc"
          bodyKey="settings.billing.billingDetails.body"
        />
      )}

      {/* Section 20: developers and API. Every panel reads a row or a constant the platform
          already keeps. API keys was removed from the map outright (HAMED, 2026-12-06): no key
          store exists, so there is no tab and no page for it — a real key system is a separate
          slice later. The rotation policy lives in section 18, not here. */}
      {`${section}/${page}` === "developers/webhooks" && <WebhooksPanel />}
      {`${section}/${page}` === "developers/connected-apps" && <ConnectedAppsPanel />}
      {`${section}/${page}` === "developers/rate-limits" && <RateLimitsPanel />}
      {`${section}/${page}` === "developers/api-logs" && (
        <GenericListPanel
          endpoint="/platform/audit-logs?source=integration"
          titleKey="settings.developers.apiLogs.title"
          descKey="settings.developers.apiLogs.desc"
          emptyKey="settings.developers.apiLogs.empty"
          footerKey="settings.developers.apiLogs.whereToEdit"
        />
      )}
      {`${section}/${page}` === "developers/developer-environment" && (
        <DeveloperEnvironmentPanel />
      )}
      {/* Section 13: AI and agents. The boundaries are design, not prompt detail, and every row
          below is the AI module's own record — an agent, a knowledge item, a provider policy, an
          evaluation — so no page here offers a control the runtime does not read. Editing happens
          in the AI console the pages link to; this is the governance view of it. */}
      {`${section}/${page}` === "ai/agent-management" && (
        <InventoryRecordsPanel
          endpoint="/ai/agents"
          titleKey="settings.ai.agents.title"
          descKey="settings.ai.agents.desc"
          emptyKey="settings.ai.agents.empty"
          loadingKey="settings.ai.agents.loading"
          loadErrorKey="settings.ai.agents.loadError"
          footerKey="settings.ai.agents.whereToEdit"
          columns={[
            { key: "name" },
            { key: "kind", kind: "badge" },
            { key: "model", kind: "num" },
            { key: "version", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/customer-agent" && (
        <InventoryRecordsPanel
          endpoint="/ai/agents"
          titleKey="settings.ai.customerAgent.title"
          descKey="settings.ai.customerAgent.desc"
          emptyKey="settings.ai.customerAgent.empty"
          loadingKey="settings.ai.customerAgent.loading"
          loadErrorKey="settings.ai.customerAgent.loadError"
          footerKey="settings.ai.customerAgent.whereToEdit"
          filter={(r) => r.kind === "customer"}
          columns={[
            { key: "name" },
            { key: "model", kind: "num" },
            { key: "temperature", kind: "num" },
            { key: "is_active", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/knowledge-sources" && (
        <InventoryRecordsPanel
          endpoint="/ai/knowledge"
          titleKey="settings.ai.knowledge.title"
          descKey="settings.ai.knowledge.desc"
          emptyKey="settings.ai.knowledge.empty"
          loadingKey="settings.ai.knowledge.loading"
          loadErrorKey="settings.ai.knowledge.loadError"
          footerKey="settings.ai.knowledge.whereToEdit"
          columns={[
            { key: "title" },
            { key: "source_type", kind: "badge" },
            { key: "status", kind: "badge" },
            { key: "visibility", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/models-and-routing" && (
        <InventoryRecordsPanel
          endpoint="/ai/provider-policies"
          titleKey="settings.ai.models.title"
          descKey="settings.ai.models.desc"
          emptyKey="settings.ai.models.empty"
          loadingKey="settings.ai.models.loading"
          loadErrorKey="settings.ai.models.loadError"
          footerKey="settings.ai.models.whereToEdit"
          columns={[
            { key: "provider" },
            { key: "status", kind: "badge" },
            { key: "data_classification", kind: "badge" },
            { key: "pii_redaction_required", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/tools-and-permissions" && (
        <InventoryRecordsPanel
          endpoint="/ai/agents"
          titleKey="settings.ai.tools.title"
          descKey="settings.ai.tools.desc"
          emptyKey="settings.ai.tools.empty"
          loadingKey="settings.ai.tools.loading"
          loadErrorKey="settings.ai.tools.loadError"
          footerKey="settings.ai.tools.whereToEdit"
          columns={[
            { key: "name" },
            { key: "kind", kind: "badge" },
            { key: "max_output_tokens", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/policies-and-safety" && (
        <InventoryRecordsPanel
          endpoint="/ai/agents"
          titleKey="settings.ai.safety.title"
          descKey="settings.ai.safety.desc"
          emptyKey="settings.ai.safety.empty"
          loadingKey="settings.ai.safety.loading"
          loadErrorKey="settings.ai.safety.loadError"
          footerKey="settings.ai.safety.whereToEdit"
          columns={[
            { key: "name" },
            { key: "kind", kind: "badge" },
            { key: "temperature", kind: "num" },
            { key: "max_output_tokens", kind: "num" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/testing-and-evaluation" && (
        <InventoryRecordsPanel
          endpoint="/ai/evaluations"
          titleKey="settings.ai.evaluations.title"
          descKey="settings.ai.evaluations.desc"
          emptyKey="settings.ai.evaluations.empty"
          loadingKey="settings.ai.evaluations.loading"
          loadErrorKey="settings.ai.evaluations.loadError"
          footerKey="settings.ai.evaluations.whereToEdit"
          columns={[
            { key: "agent_id", kind: "num" },
            { key: "prompt_version", kind: "num" },
            { key: "status", kind: "badge" },
            { key: "rollout_status", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "ai/versions-and-publishing" && (
        <InventoryRecordsPanel
          endpoint="/ai/agents"
          titleKey="settings.ai.versions.title"
          descKey="settings.ai.versions.desc"
          emptyKey="settings.ai.versions.empty"
          loadingKey="settings.ai.versions.loading"
          loadErrorKey="settings.ai.versions.loadError"
          footerKey="settings.ai.versions.whereToEdit"
          columns={[
            { key: "name" },
            { key: "version", kind: "num" },
            { key: "is_active", kind: "badge" },
          ]}
        />
      )}

      {/* Section 14: analytics and reports. Every figure below comes from the analytics module's
          own read model, never from a guess, and none of these pages edits anything — reports are
          produced by the engine, so a switch here would change nothing. */}

      {`${section}/${page}` === "analytics/dashboards" && <OverviewPanel />}

      {`${section}/${page}` === "analytics/metrics-and-indicators" && <MetricsPanel />}

      {`${section}/${page}` === "analytics/reports" && <ReportsPanel />}

      {/* Section 15: automation. The engine's own rows — workflows with their trigger event, status
          and version, plus the executions it recorded — so nothing here claims a capability the
          engine does not have. */}

      {`${section}/${page}` === "automation/rules" && (
        <InventoryRecordsPanel
          endpoint="/automation"
          titleKey="settings.automation.rules.title"
          descKey="settings.automation.rules.desc"
          emptyKey="settings.automation.rules.empty"
          loadingKey="settings.automation.rules.loading"
          loadErrorKey="settings.automation.rules.loadError"
          footerKey="settings.automation.rules.whereToEdit"
          columns={[
            { key: "name" },
            { key: "trigger_event", kind: "badge" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}

      {`${section}/${page}` === "automation/workflows" && (
        <InventoryRecordsPanel
          endpoint="/automation"
          titleKey="settings.automation.workflows.title"
          descKey="settings.automation.workflows.desc"
          emptyKey="settings.automation.workflows.empty"
          loadingKey="settings.automation.workflows.loading"
          loadErrorKey="settings.automation.workflows.loadError"
          footerKey="settings.automation.workflows.whereToEdit"
          columns={[
            { key: "name" },
            { key: "status", kind: "badge" },
            { key: "current_version", kind: "num" },
          ]}
        />
      )}

      {`${section}/${page}` === "automation/triggers-and-events" && (
        <InventoryRecordsPanel
          endpoint="/automation"
          titleKey="settings.automation.triggers.title"
          descKey="settings.automation.triggers.desc"
          emptyKey="settings.automation.triggers.empty"
          loadingKey="settings.automation.triggers.loading"
          loadErrorKey="settings.automation.triggers.loadError"
          footerKey="settings.automation.triggers.whereToEdit"
          columns={[
            { key: "trigger_event", kind: "badge" },
            { key: "name" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}

      {`${section}/${page}` === "automation/execution-attempts" && <ExecutionsPanel />}

      {`${section}/${page}` === "inventory/warehouses" && <WarehousesSettings />}

      {`${section}/${page}` === "pos/pos-settings" && <ManagerPinCard />}

      {`${section}/${page}` === "inventory/transfers" && <ModuleRecordsNote to="/cashier/inventory/movements" />}

      {`${section}/${page}` === "inventory/counts-and-adjustments" && <ModuleRecordsNote to="/cashier/inventory/stocktake" />}

      {/* The till's devices screen is the real implementation; this page reuses it rather than
          growing a second register editor beside it. */}
      {`${section}/${page}` === "pos/registers-and-devices" && <DevicesSection />}

      {/* Suppliers, orders and returns are documents, not settings. Each page shows the rows the
          purchasing module already reports and leaves the rules to the registry. */}
      {`${section}/${page}` === "purchasing/suppliers" && (
        <InventoryRecordsPanel
          endpoint="/purchasing/suppliers"
          titleKey="settings.purchasing.suppliers.title"
          descKey="settings.purchasing.suppliers.desc"
          emptyKey="settings.purchasing.suppliers.empty"
          loadingKey="settings.purchasing.suppliers.loading"
          loadErrorKey="settings.purchasing.suppliers.loadError"
          footerKey="settings.purchasing.suppliers.whereToEdit"
          columns={[
            { key: "name" },
            { key: "phone", kind: "num" },
            { key: "city", kind: "num" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}

      {`${section}/${page}` === "purchasing/purchase-orders" && (
        <InventoryRecordsPanel
          endpoint="/purchasing/purchase-orders"
          titleKey="settings.purchasing.orders.title"
          descKey="settings.purchasing.orders.desc"
          emptyKey="settings.purchasing.orders.empty"
          loadingKey="settings.purchasing.orders.loading"
          loadErrorKey="settings.purchasing.orders.loadError"
          footerKey="settings.purchasing.orders.whereToEdit"
          columns={[
            { key: "number" },
            { key: "order_date", kind: "num" },
            { key: "total", kind: "num" },
            { key: "status", kind: "badge" },
            { key: "payment_status", kind: "badge" },
          ]}
        />
      )}

      {`${section}/${page}` === "purchasing/supplier-returns" && (
        <InventoryRecordsPanel
          endpoint="/purchasing/supplier-returns"
          titleKey="settings.purchasing.returns.title"
          descKey="settings.purchasing.returns.desc"
          emptyKey="settings.purchasing.returns.empty"
          loadingKey="settings.purchasing.returns.loading"
          loadErrorKey="settings.purchasing.returns.loadError"
          footerKey="settings.purchasing.returns.whereToEdit"
          columns={[
            { key: "number" },
            { key: "return_date", kind: "num" },
            { key: "total", kind: "num" },
            { key: "status", kind: "badge" },
          ]}
        />
      )}
      {`${section}/${page}` === "locations/branch-data" && <BranchDataPanel />}
      {`${section}/${page}` === "locations/branch-hours" && <BranchHoursPanel />}
      {`${section}/${page}` === "locations/branch-staff" && <BranchStaffPanel />}
      {`${section}/${page}` === "locations/operating-scopes" && <BranchScopesPanel />}

      {POLICY_KEYS_BY_PAGE[`${section}/${page}`] && (
        <div className="space-y-2 pt-2">
          <div className="border-b border-border pb-2">
            <h2 className="font-display text-[14px] font-semibold leading-5">
              {t("settings.store.policies.title")}
            </h2>
            <p className="mt-0.5 text-[12.5px] text-muted-foreground">
              {t("settings.store.policies.desc")}
            </p>
          </div>
          <StorePolicyEditor keys={POLICY_KEYS_BY_PAGE[`${section}/${page}`]} />
        </div>
      )}

      {`${section}/${page}` === "store/business-policies" && <DepositPolicySettings />}

      {s.defs && s.defs.length > 0 && !isAnalyticsAgentHandover && !isNotificationCenterPage && (
        <div className="flex items-center gap-2 pt-2">
          <Badge tone="muted">
            {s.defs.length === 1
              ? t("settings.section.countOne")
              : t("settings.section.count", { count: s.defs.length })}
          </Badge>
        </div>
      )}

      <SaveBar
        visible={s.dirty || hasApprovalChanges}
        dirty={s.dirty}
        saving={s.saving}
        previewing={s.previewing}
        hasApprovalChanges={hasApprovalChanges}
        hasDirectChanges={hasDirectChanges}
        mayWrite={mayWrite}
        onReset={s.reset}
        onPreview={() => s.runPreview()}
        onRequestChange={() => s.submitChangeRequest()}
        onSave={s.save}
      />
    </SettingsShell>
  );
}
