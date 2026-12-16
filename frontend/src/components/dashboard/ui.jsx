import React from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ArrowUpRight, ArrowDownRight, ArrowUpLeft, ArrowDownLeft } from "lucide-react";
import { cn } from "@/lib/utils";
import { useI18n } from "@/lib/i18n";
import { formatPercent } from "@/lib/regional";

/** هيكل عظمي بلمعان — مكان مؤشر التحميل: الشاشة بتترسم بشكلها النهائي
 *  فورًا والبيانات بتملا مكانها في أجزاء من الثانية. */
export function Skeleton({ className }) {
  return <div aria-hidden="true" className={cn("skeleton rounded-xl", className)} />;
}

export function KpiSkeleton({ className }) {
  return (
    <div className={cn("rounded-2xl border border-border bg-card shadow-card p-4", className)}>
      <div className="flex items-center justify-between">
        <Skeleton className="h-3.5 w-20" />
        <Skeleton className="h-7 w-7 rounded-lg" />
      </div>
      <Skeleton className="mt-3 h-6 w-28" />
      <Skeleton className="mt-3 h-3 w-16" />
    </div>
  );
}

export function Delta({ value, className }) {
  const { lang } = useI18n();
  if (!Number.isFinite(value)) return null;
  const positive = value >= 0;
  const Icon = lang === "ar" ? (positive ? ArrowUpLeft : ArrowDownLeft) : (positive ? ArrowUpRight : ArrowDownRight);
  return (
    <span
      className={cn(
        "kpi-delta inline-flex items-center gap-0.5 text-[12px] font-semibold tabular-nums whitespace-nowrap",
        positive ? "text-success" : "text-destructive",
        className
      )}>
      
      <Icon className="h-3.5 w-3.5" />
      <bdi dir="ltr">{positive ? "+" : "−"}{formatPercent(Math.abs(value).toFixed(1))}</bdi>
      <span className="font-normal text-muted-foreground">{lang === "ar" ? "عن الثلاثين يومًا السابقة" : "vs prev. 30 days"}</span>
    </span>);

}

export function SectionCard({
  title = null,
  action = null,
  actionTo = null,
  children = null,
  className = "",
  bodyClassName = "",
  headerClassName = "",
  testid = undefined,
}) {
  return (
    <section data-testid={testid} className={cn("flex min-w-0 flex-col rounded-2xl border border-border bg-card shadow-card", className)}>
      {(title || action) &&
      <div className={cn("flex items-center justify-between gap-3 px-4 pt-3.5 pb-2.5", headerClassName)}>
          {title && <h2 className="font-display text-[15px] font-semibold leading-snug" title={typeof title === "string" ? title : undefined}>{title}</h2>}
          {action && actionTo &&
        <Link
          to={actionTo}
          className="inline-flex items-center gap-1 text-[12.5px] font-medium text-primary hover:gap-3 transition-all">

              {action}
              <ArrowRight className="h-3.5 w-3.5 rtl:-scale-x-100" />
            </Link>
        }
          {action && !actionTo &&
        <span className="text-[12.5px]">{action}</span>
        }
        </div>
      }
      <div className={cn("flex min-h-0 flex-1 flex-col px-4 pb-4", bodyClassName)}>{children}</div>
    </section>);

}

export function KpiCard({ label, value, sub = null, delta = null, to = null, accent = null, className = "" }) {
  const Wrapper = to && to !== "#" ? Link : "div";
  return (
    <Wrapper
      {...(Wrapper === Link ? { to } : {})}
      aria-label={[label, value, sub].filter((part) => typeof part === "string" || typeof part === "number").join(" — ")}
      className={cn("group relative flex h-full min-w-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-card p-4 hover:bg-surface transition-colors", className)}>
      
      <div className="flex items-center justify-between">
        <span className="min-w-0 truncate text-[12.5px] font-medium text-muted-foreground leading-snug" title={label}>{label}</span>
        {accent &&
        <span className={cn("h-7 w-7 rounded-lg grid place-items-center", accent.bg)}>
            {React.cloneElement(accent.icon, { className: cn("h-4 w-4", accent.color) })}
          </span>
        }
      </div>
      <div className="mt-2.5 flex min-w-0 flex-1 flex-col">
        <div className="font-display text-[22px] sm:text-[24px] font-semibold leading-none tabular-nums tracking-tight">
          <span className="block truncate whitespace-nowrap" title={typeof value === "string" || typeof value === "number" ? String(value) : undefined}>{value}</span>
        </div>
        <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-2">
          <span className="text-[12px] text-muted-foreground leading-snug" title={typeof sub === "string" ? sub : undefined}>{sub}</span>
          {delta != null && <Delta value={delta} className="shrink-0" />}
        </div>
      </div>
    </Wrapper>);

}

export function ProgressBar({ used, limit, tone = "primary" }) {
  const pct = Math.min(100, Math.round(used / limit * 100));
  const toneClass = {
    primary: "bg-primary",
    accent: "bg-accent",
    warning: "bg-warning",
    destructive: "bg-destructive"
  }[tone];
  return (
    <div className="h-2 w-full rounded-full bg-surface overflow-hidden">
      <div className={cn("h-full rounded-full transition-all", toneClass)} style={{ width: `${pct}%` }} />
    </div>);

}

export function StatusDot({ tone }) {
  const map = {
    primary: "bg-primary",
    accent: "bg-accent",
    warning: "bg-warning",
    destructive: "bg-destructive",
    success: "bg-success",
    muted: "bg-muted-foreground"
  };
  return <span className={cn("inline-block h-1.5 w-1.5 rounded-full", map[tone] || map.muted)} />;
}

export function Badge({ children, tone = "muted" }) {
  const map = {
    muted: "bg-surface text-muted-foreground",
    primary: "bg-primary/10 text-primary",
    accent: "bg-accent/10 text-accent",
    warning: "bg-warning/15 text-warning",
    destructive: "bg-destructive/10 text-destructive",
    success: "bg-success/15 text-success"
  };
  return (
    <span className={cn("inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11.5px] font-medium whitespace-nowrap", map[tone] || map.muted)}>
      {children}
    </span>
  );




}

export function PageHeader({ title, subtitle, actions }) {
  const { lang } = useI18n();
  return (
    <div className={cn("flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3 mb-4", lang === "ar" && "sm:flex-row-reverse")}>
      <div className={cn("min-w-0", lang === "ar" && "text-right")}>
        <h1 className="font-display text-[24px] font-semibold tracking-tight whitespace-nowrap truncate">{title}</h1>
        {subtitle && <p className="text-[13.5px] text-muted-foreground mt-1 line-clamp-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-3">{actions}</div>}
    </div>);

}