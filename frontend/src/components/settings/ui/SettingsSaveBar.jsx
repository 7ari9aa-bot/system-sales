/**
 * SaveBar — the sticky save bar for registry pages (Polaris ui-save-bar
 * pattern: the save action lives at the bottom of the form and stays visible
 * while the page scrolls, instead of hiding in the header where a long page
 * buries it).
 *
 * It renders while the page is dirty, or while it holds approval-required keys
 * (those pages offer "Request change" even before anything is typed). Same
 * actions the header used to carry, same handlers, same labels — Reset (ghost),
 * Preview (secondary), Request change (secondary, approval-required keys only),
 * Save (primary). The "unsaved changes" line shows only while dirty.
 * Copy comes from `settings.saveBar.*` in the dictionaries.
 */
import React from "react";
import { RotateCcw, Save, ShieldAlert } from "lucide-react";
import { useOptionalT } from "@/lib/i18n";
import SettingsButton from "./SettingsButton";

export default function SaveBar({
  visible,
  dirty = true,
  saving,
  previewing,
  hasApprovalChanges,
  hasDirectChanges,
  mayWrite = true,
  onReset,
  onPreview,
  onRequestChange,
  onSave,
}) {
  const t = useOptionalT();
  if (!visible) return null;
  return (
    <div
      data-testid="settings-save-bar"
      className="sticky bottom-0 z-10 mt-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--st-radius-card,10px)] border border-[var(--st-border)] bg-[var(--st-surface)] px-4 py-3 shadow-[var(--st-shadow-card)]">
        <p className="text-[12.5px] text-[var(--st-text-muted)]">
          {dirty ? t("settings.saveBar.unsaved", "You have unsaved changes") : ""}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <SettingsButton variant="ghost" size="sm" onClick={onReset} disabled={saving}>
            <RotateCcw className="h-3.5 w-3.5" />
            {t("settings.saveBar.reset", "Reset")}
          </SettingsButton>
          <SettingsButton variant="secondary" size="sm" onClick={onPreview} disabled={previewing}>
            {t("settings.saveBar.preview", "Preview")}
          </SettingsButton>
          {hasApprovalChanges && mayWrite && (
            <SettingsButton variant="secondary" size="sm" onClick={onRequestChange} disabled={saving}>
              <ShieldAlert className="h-3.5 w-3.5" />
              {saving ? "…" : t("settings.saveBar.requestChange", "Request change")}
            </SettingsButton>
          )}
          {hasDirectChanges && mayWrite && (
            <SettingsButton variant="primary" size="sm" onClick={onSave} disabled={saving}>
              <Save className="h-3.5 w-3.5" />
              {saving ? "…" : t("settings.saveBar.save", "Save")}
            </SettingsButton>
          )}
        </div>
      </div>
    </div>
  );
}
