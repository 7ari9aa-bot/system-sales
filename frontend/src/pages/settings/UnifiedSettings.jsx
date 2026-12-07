import React, { useState } from "react";

import { Save, RotateCcw, ShieldAlert, RefreshCw } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { SettingField } from "@/components/settings/SettingField";
import SettingsShell, { SettingCard } from "@/components/settings/SettingsShell";
import { useSettings } from "@/components/settings/useSettings";
import ScopeSelector from "@/components/settings/ScopeSelector";
import PreviewPanel from "@/components/settings/PreviewPanel";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import { SettingsButton, SettingsNotice, SettingsSelect, SettingsTextInput } from "@/components/settings/ui";
// The change-request reason field is the only text input on the screen, and it renders
// only when approval-required changes exist — so a missing import here crashed exactly the
// one flow that needs it (found by the live suite, not by lint: JSX names are not `no-undef`).
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";

const DOMAIN_LABELS_AR = {
  business: "النشاط والملف التجاري",
  pos: "نقطة البيع",
  inventory: "المخزون",
  purchasing: "المشتريات",
  orders: "الطلبات",
  print: "الطباعة والمستندات",
  einvoice: "الفاتورة الإلكترونية",
  customer_agent: "وكيل الذكاء الاصطناعي للعملاء",
  analytics_agent: "وكيل التحليلات",
  organization: "المؤسسة",
  branch: "الفروع",
  catalog: "الكتالوج",
  team: "الفريق",
  security: "الأمان",
  billing: "الفوترة",
  notifications: "الإشعارات",
  imports: "الاستيراد",
  capability: "القدرات",
};

const DOMAIN_LABELS_EN = {
  business: "Business & Profile",
  pos: "Point of Sale",
  inventory: "Inventory",
  purchasing: "Purchasing",
  orders: "Orders",
  print: "Print & Documents",
  einvoice: "E-Invoice",
  customer_agent: "Customer AI Agent",
  analytics_agent: "Analytics Agent",
  organization: "Organization",
  branch: "Branches",
  catalog: "Catalog",
  team: "Team",
  security: "Security",
  billing: "Billing",
  notifications: "Notifications",
  imports: "Imports",
  capability: "Capabilities",
};

export { MASKED_VALUE, isProtectedValue, SettingField } from "@/components/settings/SettingField";

export default function UnifiedSettings() {
  const { t, lang } = useI18n();
  const isAr = lang === "ar";
  const [scope, setScope] = useState("tenant");
  const [scopeId, setScopeId] = useState(null);
  const [segment, setSegment] = useState("");
  const [showPreview, setShowPreview] = useState(false);
  const [crReason, setCrReason] = useState("");

  const s = useSettings({ scope, scopeId, segment: segment || undefined });

  if (s.loading) {
    return (
      <SettingsShell
        title={t("settings.all.title")}
        subtitle={t("settings.all.subtitleLoading")}
      >
        <div className="py-8 text-center text-[13px] text-muted-foreground">
          {s.error || t("settings.all.loading")}
        </div>
      </SettingsShell>
    );
  }

  const domainLabels = isAr ? DOMAIN_LABELS_AR : DOMAIN_LABELS_EN;
  const domains = Object.keys(s.grouped).sort();

  // Split dirty keys: approval-required go to change request, rest go to direct save.
  const hasApprovalChanges = s.approvalRequiredKeys.length > 0;
  const hasDirectChanges = s.changedEntries.some((e) => !e.needsApproval);

  const handleSave = () => {
    if (hasApprovalChanges && !hasDirectChanges) return; // only approval-required → use change request
    s.save();
  };

  const handleSubmitChangeRequest = () => {
    s.submitChangeRequest(crReason || undefined);
    setCrReason("");
  };

  const noticeText = {
    saved: t("settings.all.saved"),
    saved_with_pending: t("settings.all.savedWithPending"),
    change_request_submitted: t("settings.all.crSubmitted"),
    change_request_approved: t("settings.all.crApproved"),
    change_request_rejected: t("settings.all.crRejected"),
  }[s.notice];

  return (
    <SettingsShell
      title={t("settings.all.title")}
      subtitle={t("settings.all.subtitle")}
      actions={
        <div className="flex items-center gap-2">
          {s.dirty && (
            <SettingsButton variant="secondary" size="sm" onClick={s.reset} disabled={s.saving}>
              <RotateCcw className="h-3.5 w-3.5" />
              {t("settings.all.reset")}
            </SettingsButton>
          )}
          {s.dirty && (
            <SettingsButton
              variant="secondary"
              size="sm"
              onClick={() => {
                const next = !showPreview;
                setShowPreview(next);
                // Opening the preview asks the server: the diff alone cannot say which key is
                // out of range or which one needs approval.
                if (next) s.runPreview();
              }}
              disabled={s.previewing}
            >
              {t("settings.all.preview")}
            </SettingsButton>
          )}
          {hasApprovalChanges && (
            <SettingsButton
              size="sm"
              variant="secondary"
              onClick={handleSubmitChangeRequest}
              disabled={s.saving}
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              {s.saving ? "…" : t("settings.all.requestChange")}
            </SettingsButton>
          )}
          {hasDirectChanges && (
            <SettingsButton variant="primary" size="sm" onClick={handleSave} disabled={!s.dirty || s.saving}>
              <Save className="h-3.5 w-3.5" />
              {s.saving ? "…" : t("settings.all.save")}
            </SettingsButton>
          )}
        </div>
      }
    >
      {/* Scope + segment selectors */}
      <div className="flex flex-wrap items-center gap-3">
        <ScopeSelector
          scope={scope}
          scopeId={scopeId}
          onScopeChange={(v) => { setScope(v); setScopeId(null); }}
          onScopeIdChange={setScopeId}
          isAr={isAr}
        />
        <SettingsSelect
          width="sm"
          value={segment || "all"}
          onValueChange={(v) => setSegment(v === "all" ? "" : v)}
          options={[
            { value: "all", label: t("settings.all.segmentAll") },
            { value: "retail", label: t("settings.enum.business.type.retail") },
            { value: "fnb", label: t("settings.enum.business.type.fnb") },
            { value: "services", label: t("settings.enum.business.type.services") },
            { value: "wholesale", label: t("settings.enum.business.type.wholesale") },
          ]}
          placeholder={t("settings.all.segment")}
        />
      </div>

      {/* 409 conflict banner */}
      {s.conflict && (
        <SettingsNotice tone="warning">
          <span className="flex items-center gap-2">
            <RefreshCw className="h-3.5 w-3.5 shrink-0" />
            <span className="flex-1">
              {(() => {
                // The server names the keys that moved. Blaming the whole form made the owner
                // re-check every field; naming them makes the reload decision an informed one.
                const keys = s.conflict.keys || [];
                const list = keys.join(isAr ? "، " : ", ");
                if (!keys.length) return t("settings.all.conflictNoKeys");
                return t("settings.all.conflictWithKeys", { list });
              })()}
            </span>
            <SettingsButton
              size="sm"
              variant="secondary"
              className="h-7 text-[11px]"
              onClick={() => window.location.reload()}
            >
              {t("settings.all.refresh")}
            </SettingsButton>
          </span>
        </SettingsNotice>
      )}

      {/* Error banner */}
      {s.error && <SettingsNotice tone="error">{s.error}</SettingsNotice>}

      {/* Success / notice banner */}
      {noticeText && !s.conflict && (
        <SettingsNotice tone="success">{noticeText}</SettingsNotice>
      )}

      {/* Change request reason input (when approval-required changes exist) */}
      {hasApprovalChanges && (
        <div className="flex items-center gap-2">
          <SettingsTextInput
            className="w-[300px]"
            placeholder={t("settings.all.reason")}
            value={crReason}
            onChange={(e) => setCrReason(e.target.value)}
          />
        </div>
      )}

      {/* What the server says this save would do — before anything is written */}
      {showPreview && s.preview && (
        <div className="rounded-lg border border-border bg-muted/30 p-3 text-[12px]" data-testid="settings-server-preview">
          {s.preview.error ? (
            <div role="alert" className="text-destructive">{s.preview.error}</div>
          ) : (
            <>
              <div className="mb-2 text-[11px] text-muted-foreground">
                {t("settings.all.serverCheck")}
              </div>
              <ul className="space-y-1">
                {s.preview.keys.map((entry) => (
                  <li key={entry.key} className="flex flex-wrap items-center gap-2" data-action={entry.action}>
                    <span className="font-medium">{entry.key}</span>
                    <span className="text-muted-foreground">
                      {String(entry.current)} → {String(entry.proposed)}
                    </span>
                    {entry.action === "unchanged" && (
                      <span className="text-muted-foreground">{t("settings.all.unchanged")}</span>
                    )}
                    {entry.action === "invalid" && (
                      <span className="text-destructive">{entry.error}</span>
                    )}
                    {entry.needs_approval && entry.action === "change" && (
                      <span className="text-[var(--st-warning)]">{t("settings.all.needsApproval")}</span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      {/* Preview panel */}
      {showPreview && s.dirty && (
        <PreviewPanel
          changedEntries={s.changedEntries}
          scope={scope}
        />
      )}

      {/* Change request list */}
      <ChangeRequestList
        changeRequests={s.changeRequests}
        onApprove={(id) => s.approveChangeRequest(id)}
        onReject={(id) => s.rejectChangeRequest(id)}
        isAr={isAr}
      />

      <Accordion type="multiple" defaultValue={[domains[0] || ""]} className="w-full">
        {domains.map((dom) => {
          const domDefs = s.grouped[dom];
          const label = domainLabels[dom] || dom;
          return (
            <AccordionItem key={dom} value={dom}>
              <AccordionTrigger className="text-[14px] font-semibold hover:no-underline">
                {label}
                <span className="ml-2 text-[11px] font-normal text-muted-foreground">
                  ({domDefs.length})
                </span>
              </AccordionTrigger>
              <AccordionContent>
                <SettingCard>
                  {domDefs.map((defn) => (
                    <SettingField
                      key={defn.key}
                      defn={defn}
                      value={s.values[defn.key]}
                      onChange={s.setValue}
                      isAr={isAr}
                    />
                  ))}
                </SettingCard>
              </AccordionContent>
            </AccordionItem>
          );
        })}
      </Accordion>
    </SettingsShell>
  );
}
