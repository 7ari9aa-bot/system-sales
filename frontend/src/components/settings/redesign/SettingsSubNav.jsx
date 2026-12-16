/**
 * SettingsSubNav — one function, one page (HAMED 2026-12-16: every
 * function gets its own independent page, no clutter). Each settings
 * area renders this row of links to its sibling function pages; the
 * current page is marked, never a stacked scroll of every function.
 * Items: [{ to, label }] — labels arrive already translated.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export default function SettingsSubNav({ items, current }) {
  const t = useT();
  return (
    <nav
      aria-label={t("rd.subnav.label", "وظائف هذا القسم")}
      data-testid="settings-subnav"
      className="flex flex-wrap gap-2"
    >
      {items.map((item) => {
        const active = item.to === current;
        return (
          <Link
            key={item.to}
            to={item.to}
            aria-current={active ? "page" : undefined}
            className={cn(
              "rounded-full border px-3.5 py-1.5 text-[13px] font-medium transition-colors",
              active
                ? "border-[var(--st-accent,#0b6e5d)] bg-[var(--st-accent-soft,#e6f2ef)] font-semibold text-[var(--st-accent-dark,#085548)]"
                : "border-border bg-[var(--st-surface)] text-foreground hover:bg-muted/60",
            )}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
