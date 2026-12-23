/**
 * SettingsSubNav — one function, one page (HAMED 2026-12-16: every
 * function gets its own independent page, no clutter). Each settings
 * area renders this row of links to its sibling function pages; the
 * current page is marked, never a stacked scroll of every function.
 * Items: [{ to, label }] — labels arrive already translated.
 */
import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Old stacked-page anchors (#staff-pin-section, #receipt-tax-section…)
 * land on the function's own page. `map` is hash -> route; only the
 * area's parent page passes it, so a hash that belongs to the page
 * itself (search highlight targets) is never bounced away.
 */
export function useLegacyHashRedirect(map) {
  const navigate = useNavigate();
  React.useEffect(() => {
    const target = map?.[window.location.hash];
    if (target) navigate(target, { replace: true });
  }, [map, navigate]);
}

/** Confirm before a sub-nav click discards unsaved edits. */
export function guardUnsavedNavigation(event, dirty, t) {
  if (!dirty) return;
  const message = t(
    "rd.subnav.unsavedConfirm",
    "لديك تغييرات غير محفوظة، وستفقدها إذا غادرت هذه الصفحة. هل تريد المتابعة؟",
  );
  if (!window.confirm(message)) event.preventDefault();
}

export default function SettingsSubNav({ items, current, onNavigate }) {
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
            onClick={active ? undefined : onNavigate}
            className={cn(
              "inline-flex min-h-9 min-w-0 items-center break-words rounded-full border px-3.5 py-1.5 text-[13px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--st-focus)] active:bg-[var(--st-accent-soft)]",
              active
                ? "border-[var(--st-accent)] bg-[var(--st-accent-soft)] font-semibold text-[var(--st-accent-dark)]"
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
