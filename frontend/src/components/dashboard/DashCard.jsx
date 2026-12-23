import React from "react";
import { Link } from "react-router-dom";
import { ArrowDownLeft, ArrowDownRight, ArrowRight, ArrowUpLeft, ArrowUpRight } from "lucide-react";
import { Card } from "@/components/ds";
import "@/components/ds/ds.css";
import { useI18n } from "@/lib/i18n";
import { formatPercent } from "@/lib/regional";

/**
 * Home/dashboard cards on the ds contract (phase 4): teal tokens, cashier
 * density (16px card padding, 12/13px meta), one focus ring, logical
 * properties so RTL mirrors. Replaces the dashboard/ui.jsx KpiCard /
 * SectionCard dialect on the home surfaces only — ui.jsx keeps serving
 * the pages not yet migrated.
 */
export const DASH_FOCUS =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";
export const DASH_LINK_BTN = `ds-btn ds-btn--ghost ds-btn--sm ${DASH_FOCUS}`;

export function DashSkeleton({ className = "" }) {
  return <div aria-hidden="true" className={`ds-skeleton ${className}`} />;
}

export function DashDelta({ value }) {
  const { lang } = useI18n();
  if (!Number.isFinite(value)) return null;
  const positive = value >= 0;
  const Icon = lang === "ar"
    ? (positive ? ArrowUpLeft : ArrowDownLeft)
    : (positive ? ArrowUpRight : ArrowDownRight);
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 text-[12px] font-semibold tabular-nums whitespace-nowrap ${positive ? "text-[var(--ds-success)]" : "text-[var(--ds-danger)]"}`}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      <bdi dir="ltr">{positive ? "+" : "−"}{formatPercent(Math.abs(value).toFixed(1))}</bdi>
      <span className="font-normal text-[var(--ds-ink-muted)]">
        {lang === "ar" ? "عن الثلاثين يومًا السابقة" : "vs prev. 30 days"}
      </span>
    </span>
  );
}

/** KPI card that navigates: label + icon chip, tabular value, sub + delta. */
export function DashKpi({ label, value, sub = null, delta = null, to = null, icon: Icon = null, className = "" }) {
  const Wrapper = to && to !== "#" ? Link : "div";
  return (
    <Wrapper
      {...(Wrapper === Link ? { to } : {})}
      aria-label={[label, value, sub].filter((part) => typeof part === "string" || typeof part === "number").join(" — ")}
      className={`ds-card flex h-full min-w-0 flex-col p-4 transition-colors hover:bg-[var(--ds-surface-subtle)] ${DASH_FOCUS} ${className}`}
    >
      <span className="flex items-center justify-between gap-2">
        <span className="min-w-0 truncate text-[12px] font-medium leading-snug text-[var(--ds-ink-muted)]" title={label}>{label}</span>
        {Icon && (
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]">
            <Icon className="h-4 w-4" aria-hidden="true" />
          </span>
        )}
      </span>
      <span className="mt-2 flex min-w-0 flex-1 flex-col">
        <span
          className="block truncate whitespace-nowrap text-[24px] font-semibold leading-none tabular-nums"
          title={typeof value === "string" || typeof value === "number" ? String(value) : undefined}
        >
          {value}
        </span>
        <span className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-2">
          <span className="text-[12px] leading-snug text-[var(--ds-ink-muted)]" title={typeof sub === "string" ? sub : undefined}>{sub}</span>
          {delta != null && <DashDelta value={delta} />}
        </span>
      </span>
    </Wrapper>
  );
}

export function DashKpiSkeleton({ className = "" }) {
  return (
    <div aria-hidden="true" className={`ds-card p-4 ${className}`}>
      <div className="flex items-center justify-between">
        <DashSkeleton className="h-3.5 w-20" />
        <DashSkeleton className="h-7 w-7 rounded-lg" />
      </div>
      <DashSkeleton className="mt-3 h-6 w-28" />
      <DashSkeleton className="mt-3 h-3 w-16" />
    </div>
  );
}

/** Section card: title row (action link at the logical end) + body. */
export function DashSection({ title = null, action = null, actionTo = null, testid = undefined, className = "", children }) {
  return (
    <Card data-testid={testid} className={`flex min-w-0 flex-col p-4 ${className}`}>
      {(title || action) && (
        <div className="mb-2 flex items-center justify-between gap-3">
          {title && (
            <h2 className="min-w-0 text-[15px] font-semibold leading-snug" title={typeof title === "string" ? title : undefined}>
              {title}
            </h2>
          )}
          {action && actionTo && (
            <Link to={actionTo} className={`${DASH_LINK_BTN} shrink-0`}>
              {action}
              <ArrowRight className="h-3.5 w-3.5 rtl:-scale-x-100" aria-hidden="true" />
            </Link>
          )}
          {action && !actionTo && <span className="text-[12px]">{action}</span>}
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col">{children}</div>
    </Card>
  );
}
