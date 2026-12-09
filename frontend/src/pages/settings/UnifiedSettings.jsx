import React, { useState } from "react";

import { Save, RotateCcw, ShieldAlert, RefreshCw } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { SettingField } from "@/components/settings/SettingField";
import SettingsShell from "@/components/settings/SettingsShell";
import { useSettings } from "@/components/settings/useSettings";
import ScopeSelector from "@/components/settings/ScopeSelector";
import PreviewPanel from "@/components/settings/PreviewPanel";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import { SettingsButton, SettingsNotice, SettingsSelect, SettingsTextInput } from "@/components/settings/ui";
// The change-request reason field is the only text input on the screen, and it renders
// only when approval-required changes exist — so a missing import here crashed exactly the
// one flow that needs it (found by the live suite, not by lint: JSX names are not `no-undef`).
import { SectionRail, FoldedSection } from "@/components/settings/redesign/SettingsPrimitives";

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
  pricing: "الأسعار",
  voice: "الصوت",
  reports: "التقارير",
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
  pricing: "Pricing",
  voice: "Voice",
  reports: "Reports",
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
  const [query, setQuery] = useState("");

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
  const q = query.trim().toLowerCase();
  const grouped = q
    ? Object.fromEntries(Object.entries(s.grouped).map(([dom, defs]) => [dom,
        defs.filter((d) => [d.key, d.label_ar, d.label_en, d.description_ar, d.description_en]
          .some((v) => String(v || "").toLowerCase().includes(q)))]).filter(([, defs]) => defs.length))
    : s.grouped;
  const domains = Object.keys(grouped).sort();
  const guardDirty = () => !s.dirty || window.confirm(isAr ? "عندك تعديلات لسه ما اتحفظتش — هتضيع لو كمّلت. تكمل؟" : "You have unsaved changes — they will be lost. Continue?");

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
      {/* Scope overrides + segment: tenant / branch / warehouse values. */}
      <SectionRail title={isAr ? "النطاق" : "Scope"} desc={isAr ? "القيم دي بتتطبق على المحل كله أو فرع أو مخزن بعينه." : "Values apply to the whole shop, one branch, or one warehouse."}>
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <ScopeSelector
          scope={scope}
          scopeId={scopeId}
          onScopeChange={(v) => { if (guardDirty()) { setScope(v); setScopeId(null); } }}
          onScopeIdChange={(v) => { if (guardDirty()) setScopeId(v); }}
          isAr={isAr}
        />
        <SettingsSelect
          width="sm"
          value={segment || "all"}
          onValueChange={(v) => { if (guardDirty()) setSegment(v === "all" ? "" : v); }}
          options={[
            { value: "all", label: t("settings.all.segmentAll") },
            { value: "retail", label: t("settings.enum.business.type.retail") },
            { value: "fnb", label: t("settings.enum.business.type.fnb") },
            { value: "services", label: t("settings.enum.business.type.services") },
            { value: "wholesale", label: t("settings.enum.business.type.wholesale") },
          ]}
          placeholder={t("settings.all.segment")}
        />
        <SettingsTextInput
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={isAr ? "ابحث في كل الإعدادات…" : "Search all settings…"}
          aria-label={isAr ? "ابحث في كل الإعدادات" : "Search all settings"}
          data-testid="settings-all-search"
        />
      </div>
      </SectionRail>
      {q && domains.length === 0 && (
        <SettingsNotice tone="info">{isAr ? "مفيش إعداد مطابق لبحثك." : "No setting matches your search."}</SettingsNotice>
      )}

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
                    <span className="font-medium">{(() => { const d = (s.defs || []).find((x) => x.key === entry.key); return d ? (isAr ? d.label_ar || entry.key : d.label_en || entry.key) : entry.key; })()}</span>
                    <span className="text-muted-foreground">
                      {typeof entry.current === "number" ? Number(entry.current.toFixed(4)) : String(entry.current)} → {typeof entry.proposed === "number" ? Number(entry.proposed.toFixed(4)) : String(entry.proposed)}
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

      {/* Change-request approval: sensitive changes wait here. */}
      <SectionRail title={isAr ? "طلبات التغيير" : "Change requests"} desc={isAr ? "التغييرات الحساسة بتتنفذ بعد اعتمادها هنا." : "Sensitive changes apply after approval here."}>
      {(s.changeRequests?.length ?? 0) === 0 ? (
        <p className="px-4 py-3 text-[13px] text-muted-foreground">{isAr ? "مفيش طلبات تغيير مستنية اعتماد دلوقتي." : "No change requests are waiting for approval."}</p>
      ) : (
        <div className="px-4 py-3">
          <ChangeRequestList
            changeRequests={s.changeRequests}
            onApprove={(id) => s.approveChangeRequest(id)}
            onReject={(id) => s.rejectChangeRequest(id)}
            isAr={isAr}
          />
        </div>
      )}
      </SectionRail>

      {domains.map((dom, index) => {
        const domDefs = grouped[dom];
        const label = domainLabels[dom] || dom;
        return (
          <FoldedSection
            key={dom}
            title={label}
            desc={isAr ? `${domDefs.length} إعداد` : `${domDefs.length} settings`}
            defaultOpen={index === 0 || Boolean(q)}
          >
            <div className="px-4 py-2">
              {domDefs.map((defn) => (
                <SettingField
                  key={defn.key}
                  defn={defn}
                  value={s.values[defn.key]}
                  onChange={s.setValue}
                  isAr={isAr}
                />
              ))}
            </div>
          </FoldedSection>
        );
      })}
    </SettingsShell>
  );
}
