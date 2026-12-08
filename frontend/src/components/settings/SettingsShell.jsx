/**
 * The shell every settings page renders through: page title + subtitle, then
 * the page's cards. The look comes from the settings design system
 * (`components/settings/ui/`): one card surface on the quiet canvas, 10px
 * radius, and the full available content width. HAMED's density rule
 * (2026-12-08) overrides the old narrow form column: wide screens get
 * two-column groups/rows from the page, never a half-empty half-screen.
 *
 * `scope` is intentionally NOT a prop here: the scope badge lives in the
 * SettingsLayout header, derived from the route, so it covers every settings
 * page — including the hand-built wrappers (workspace, team) that never render
 * this shell at all.
 */
import React from "react";
import { cn } from "@/lib/utils";
import SettingsCard from "@/components/settings/ui/SettingsCard";

export default function SettingsShell({ title, subtitle, children, actions }) {
  return (
    <div className="rs-shell-page w-full animate-fade-in">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div className="min-w-0">
          <h1 className="font-display text-[20px] font-semibold leading-[1.35] tracking-tight text-[var(--st-text)]">
            {title}
          </h1>
          {subtitle && (
            <p className="mt-1 text-[13px] leading-snug text-[var(--st-text-muted)]">
              {subtitle}
            </p>
          )}
        </div>
        {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
      </div>
      <div className="rs-section-stack mt-4">{children}</div>
    </div>
  );
}

// One card = one job: a header (title + description + optional actions), a body,
// an optional footer. The implementation lives in the design system so new
// pages import it from there; this re-export keeps every existing import
// (`SettingCard` from SettingsShell) working with the new look.
export function SettingCard({ title, desc, children, className, footer, actions, plain }) {
  return (
    <SettingsCard title={title} desc={desc} actions={actions} footer={footer} className={className} plain={plain}>
      {children}
    </SettingsCard>
  );
}

export function SettingRow({ label, desc, children, last, stretch }) {
  return (
    <div
      className={cn(
        "rs-dense-row grid items-center gap-x-5 gap-y-0.5 px-4 py-1.5 min-h-[46px] sm:grid-cols-[minmax(170px,280px)_minmax(0,400px)] sm:justify-start",
        !last && "border-b border-[var(--st-border)]"
      )}
    >
      <div className="min-w-0">
        <div className="text-[13px] font-medium leading-5 text-[var(--st-text)]">{label}</div>
        {desc && (
          <div className="mt-0.5 text-[12px] leading-snug text-[var(--st-text-muted)]">{desc}</div>
        )}
      </div>
      <div className={cn(stretch ? "rs-setting-control-wide min-w-0" : "min-w-0")}>{children}</div>
    </div>
  );
}
