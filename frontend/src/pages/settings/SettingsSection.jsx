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
import SettingsShell, { SettingCard } from "@/components/settings/SettingsShell";
import { SettingField } from "@/components/settings/SettingField";
import { SaveBar, EmptyState } from "@/components/settings/ui";
import StorePolicyEditor from "@/components/settings/StorePolicyEditor";
import BranchesPanel from "@/components/settings/BranchesPanel";
import { StaticNotePanel } from "@/components/settings/DataPanels";
import ManagerPinCard from "@/components/settings/ManagerPinCard";
import DevicesSection from "@/pages/settings/pos/DevicesSection";
import EtaConnectionPanel from "@/components/settings/EtaConnectionPanel";
import EtaIdentityPanel from "@/components/settings/EtaIdentityPanel";
import EtaReceiptsPanel from "@/components/settings/EtaReceiptsPanel";

import DepositPolicySettings from "@/components/settings/DepositPolicySettings";
import {
  InvoicesPanel,
  PlanUsagePanel,
  SubscriptionPanel,
} from "@/components/settings/BillingPanels";


import { useSettings } from "@/components/settings/useSettings";
import { sectionPages } from "@/components/settings/settingsManifest";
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
  pricing: "الأسعار",
  voice: "الصوت",
  reports: "التقارير",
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
  pricing: "Pricing",
  voice: "Voice",
  reports: "Reports",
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
  // Section 21 (ETA): the identity page edits the business_profiles row, not registry
  // keys, and the receipts page reads the merchant receipt endpoints — neither holds
  // registry keys of its own, so neither may show "this page has no settings yet".
  "einvoice/identity",
  "einvoice/receipts",
  // Section 19: the plan, its metering and its invoices are rows the billing module owns,
  // and billing-details points at the legal identity edited on the einvoice identity page.
  "billing/current-plan",
  "billing/usage",
  "billing/invoices",
  "billing/billing-details",
  // A panel page with no registry keys of its own: the devices screen is the
  // page, so the generic "no settings on this page yet" notice must not sit above it.
  "pos/registers-and-devices",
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

export default function SettingsSection({ section, page: pageProp }) {
  const { page: pageParam } = useParams();
  // Literal routes (einvoice/receipts) have no :page param — the prop is
  // the page. Without it the receipts panel never rendered (audit F P1-4).
  const page = pageProp ?? pageParam;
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

      {scoped && (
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


      {domains.map((domain) => (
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





      {/* Section 21 (ETA): the connection page carries the tills and the live status
          beside the two registry switches; the identity page edits the business_profiles
          row; the receipts page reads the merchant receipt endpoints. The invoice-defaults
          page is registry keys only, rendered generically above. */}
      {`${section}/${page}` === "einvoice/connection" && <EtaConnectionPanel />}

      {`${section}/${page}` === "einvoice/identity" && <EtaIdentityPanel />}

      {`${section}/${page}` === "einvoice/receipts" && <EtaReceiptsPanel />}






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





      {`${section}/${page}` === "pos/pos-settings" && <ManagerPinCard />}

      {/* The till's devices screen is the real implementation; this page reuses it rather than
          growing a second register editor beside it. */}
      {`${section}/${page}` === "pos/registers-and-devices" && <DevicesSection />}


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

      {s.defs && s.defs.length > 0 && (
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
