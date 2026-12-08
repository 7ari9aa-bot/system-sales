/**
 * SettingsCard — the canonical card for settings pages.
 *
 * Polaris/GitHub shape: a white surface on the quiet canvas, one hairline
 * border, 10px radius, a soft shadow, compact padding. One card = one job:
 * a header (title + description + optional actions), a body, an optional
 * footer (notes, or a save bar's quiet cousin). Rows inside the body are
 * separated by hairlines, not by nested boxes — the old "card floating on a
 * card" is what made the pages read as panels on panels.
 *
 * SettingsShell's SettingCard delegates here, so every existing panel gets
 * the new look without an import change.
 */
import React from "react";
import { cn } from "@/lib/utils";

export default function SettingsCard({ title, desc, actions, footer, children, className, testId, plain = false }) {
  if (plain) {
    // Inside a rail card already: no second border/background/title block.
    return (
      <section data-testid={testId} className={cn("min-w-0", className)}>
        {title ? <h3 className="text-[13.5px] font-semibold text-[var(--st-text)]">{title}</h3> : null}
        {desc ? <p className="mt-0.5 text-[12.5px] leading-relaxed text-[var(--st-text-muted)]">{desc}</p> : null}
        <div className={title || desc ? "mt-2" : ""}>{children}</div>
        {footer ? <div className="mt-2 text-[12px] leading-relaxed text-[var(--st-text-muted)]">{footer}</div> : null}
      </section>
    );
  }
  return (
    <section
      data-testid={testId}
      className={cn(
        "settings-card min-w-0 rounded-[var(--st-radius-card,10px)] border border-[var(--st-border)] bg-[var(--st-surface)] shadow-[var(--st-shadow-card)]",
        className
      )}
    >
      {(title || desc || actions) && (
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--st-border)] px-4 py-2.5 sm:px-5">
          <div className="min-w-0">
            {title && (
              <h2 className="font-display text-[14px] font-semibold leading-6 text-[var(--st-text)]">
                {title}
              </h2>
            )}
            {desc && (
              <p className="mt-0.5 text-[12.5px] leading-relaxed text-[var(--st-text-muted)]">{desc}</p>
            )}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className="px-4 py-2 sm:px-5">{children}</div>
      {footer && (
        <div className="border-t border-[var(--st-border)] px-4 py-2 text-[12px] leading-relaxed text-[var(--st-text-muted)] sm:px-5">
          {footer}
        </div>
      )}
    </section>
  );
}
