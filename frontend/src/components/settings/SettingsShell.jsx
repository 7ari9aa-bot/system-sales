/**
 * The shell every settings page renders through: page title + subtitle, then
 * the page's cards. The look comes from the settings design system
 * (`components/settings/ui/`): one card surface on the quiet canvas, 10px
 * radius, generous whitespace, a content column capped at 880px so long forms
 * read as forms instead of full-width tables (Polaris/GitHub settings shape).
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
    <div className="w-full max-w-[var(--st-content-max,880px)] space-y-4 animate-fade-in">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div className="min-w-0">
          <h1 className="font-display text-[20px] font-semibold leading-[1.35] tracking-tight text-[var(--st-text)]">
            {title}
          </h1>
          {subtitle && (
            <p className="mt-1 max-w-xl text-[13px] leading-relaxed text-[var(--st-text-muted)]">
              {subtitle}
            </p>
          )}
        </div>
        {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

// One card = one job: a header (title + description + optional actions), a body,
// an optional footer. The implementation lives in the design system so new
// pages import it from there; this re-export keeps every existing import
// (`SettingCard` from SettingsShell) working with the new look.
export function SettingCard({ title, desc, children, className, footer, actions }) {
  return (
    <SettingsCard title={title} desc={desc} actions={actions} footer={footer} className={className}>
      {children}
    </SettingsCard>
  );
}

export function SettingRow({ label, desc, children, last, stretch }) {
  return (
    <div
      className={cn(
        "flex flex-col sm:flex-row sm:items-center sm:justify-between gap-x-6 gap-y-1.5 py-3",
        !last && "border-b border-[var(--st-border)]"
      )}
    >
      <div className="min-w-0">
        <div className="text-[13px] font-medium leading-5 text-[var(--st-text)]">{label}</div>
        {desc && (
          <div className="mt-0.5 text-[12px] leading-relaxed text-[var(--st-text-muted)]">{desc}</div>
        )}
      </div>
      <div className={cn(stretch ? "min-w-0 max-sm:w-full" : "shrink-0")}>{children}</div>
    </div>
  );
}
