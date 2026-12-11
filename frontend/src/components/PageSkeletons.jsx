import React from "react";

/**
 * Page-matched loading skeletons (loading-root round, 2026-12-09).
 *
 * One geometry per top route, shared by every loading layer so a load is
 * ONE stage, never generic-cards -> page-skeleton -> content:
 *  - DashboardLayout's route Suspense fallback (chunk downloading),
 *  - AppShellSkeleton's content area (session check on hard refresh,
 *    `boot` tone: explicit bsk-* palette, it renders outside the
 *    dashboard theme scope where bg-card/bg-muted are white/transparent),
 *  - the page's own data-loading state (Analytics).
 *
 * Geometry mirrors the final pages edge-to-edge (hairline gap-5 grids,
 * no floating cards): analytics = title row + 6 KPI cells + 9 cards at
 * final spans (6/3/3, 4/4/4, 4/4/4); dashboard = 5 KPI cells +
 * needs-attention strip + chart/inventory 2/1 grid. Cells are white
 * panels with grey pulsing bars inside — an empty white cell reads as a
 * broken card, bars read as loading.
 */

function tone(boot) {
  return boot
    ? { cell: "bsk-card", bar: "bsk-bar", line: "bsk-line", page: "bsk-bg" }
    : { cell: "rounded-2xl border border-border bg-card shadow-card", bar: "bg-muted", line: "bg-border", page: "bg-background" };
}

function Bar({ t, className }) {
  return <div aria-hidden="true" className={`animate-pulse rounded ${t.bar} ${className}`} />;
}

function CardSkeleton({ t, span, height }) {
  return (
    <div aria-hidden="true" className={`flex min-w-0 flex-col gap-3 px-3.5 py-3 ${t.cell} ${span} ${height}`}>
      <Bar t={t} className="h-3.5 w-2/5" />
      <Bar t={t} className="h-7 w-1/3" />
      <Bar t={t} className="h-3 w-full" />
      <Bar t={t} className="h-3 w-5/6" />
      <Bar t={t} className="h-3 w-4/6" />
      <div className="mt-auto">
        <Bar t={t} className="h-3 w-1/2" />
      </div>
    </div>
  );
}

const ANALYTICS_CARD_ROWS = [
  ["sm:col-span-2 lg:col-span-6", "lg:col-span-3", "lg:col-span-3"],
  ["lg:col-span-4", "lg:col-span-4", "lg:col-span-4"],
  ["lg:col-span-4", "lg:col-span-4", "lg:col-span-4"],
];

/**
 * Analytics overview skeleton. `chrome` adds the page wrapper + title row
 * (route/boot layers, where the page itself has not mounted); the page's
 * own loading state already renders those, so it uses chrome={false} and
 * only the KPI/card grids swap in — same cells either way.
 */
export function AnalyticsSkeleton({ boot = false, chrome = true }) {
  const t = tone(boot);
  const grids = (
    <>
      <div className={`grid grid-cols-3 gap-5 lg:grid-cols-12`}>
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} aria-hidden="true" className={`min-w-0 px-3 py-2.5 lg:col-span-2 ${t.cell}`}>
            <Bar t={t} className="h-3 w-3/5" />
            <Bar t={t} className="mt-1.5 h-5 w-4/5" />
            <Bar t={t} className="mt-1.5 h-3 w-2/3" />
          </div>
        ))}
      </div>
      <div className={`grid gap-5 sm:grid-cols-2 lg:grid-cols-12`}>
        {ANALYTICS_CARD_ROWS.flatMap((row, r) =>
          row.map((span, i) => (
            <CardSkeleton key={`${r}-${i}`} t={t} span={span} height={["min-h-[376px]", "min-h-[309px]", "min-h-[347px]"][r]} />
          )),
        )}
      </div>
    </>
  );
  if (!chrome) return <div aria-busy="true">{grids}</div>;
  return (
    <div
      aria-busy="true"
      data-testid="analytics-skeleton"
      className={`pt-4 ${boot ? "" : t.page}`}
    >
      <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-3 px-3.5">
        <Bar t={t} className="h-7 w-36" />
        <Bar t={t} className="ms-auto h-8 w-64 max-w-full rounded-full" />
      </div>
      {grids}
    </div>
  );
}

function KpiSkeletonCell({ t, className = "" }) {
  return (
    <div aria-hidden="true" className={`p-4 ${t.cell} ${className}`}>
      <div className="flex items-center justify-between">
        <Bar t={t} className="h-3.5 w-20" />
        <Bar t={t} className="h-7 w-7 rounded-lg" />
      </div>
      <Bar t={t} className="mt-3 h-6 w-28 max-w-full" />
      <Bar t={t} className="mt-3 h-3 w-16" />
    </div>
  );
}

/** Dashboard home skeleton: 5 KPI + attention strip + chart/inventory. */
export function DashboardSkeleton({ boot = false }) {
  const t = tone(boot);
  return (
    <div
      aria-busy="true"
      data-testid="dashboard-skeleton"
      className={`grid gap-5`}
    >
      {/* The page title row — without it every load jumped by its height. */}
      <Bar t={t} className="h-7 w-72 max-w-[80%]" />
      <div className={`grid grid-cols-2 gap-5 xl:grid-cols-5`}>
        {[0, 1, 2, 3, 4].map((i) => (
          <KpiSkeletonCell key={i} t={t} className={i === 4 ? "col-span-2 xl:col-span-1" : ""} />
        ))}
      </div>
      {/* No needs-attention strip: that card renders only when there are
          approvals/unread (live17), so an unconditional strip in the
          skeleton always collapsed on load — the mismatch jump. */}
      <div className={`grid grid-cols-1 gap-5 xl:grid-cols-3`}>
        <div aria-hidden="true" className={`min-h-0 px-3 py-3 xl:col-span-2 ${t.cell}`}>
          <Bar t={t} className="h-4 w-48 max-w-[60%]" />
          <Bar t={t} className="mt-3 h-[200px] w-full rounded-none" />
        </div>
        <div aria-hidden="true" className={`min-h-0 px-3 py-3 xl:col-span-1 ${t.cell}`}>
          <Bar t={t} className="h-4 w-40 max-w-[60%]" />
          {[0, 1, 2, 3].map((i) => (
            <Bar key={i} t={t} className="mt-4 h-4 w-full" />
          ))}
        </div>
      </div>
    </div>
  );
}

/** Generic fallback for routes without a page-matched skeleton yet. */
export function GenericSkeleton({ boot = false }) {
  const t = tone(boot);
  return (
    <div aria-busy="true" className="space-y-4">
      <Bar t={t} className="h-7 w-48 rounded-lg" />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} aria-hidden="true" className={`h-28 animate-pulse rounded-none ${boot ? t.cell : t.bar}`} />
        ))}
      </div>
      <div aria-hidden="true" className={`h-64 animate-pulse rounded-none ${boot ? t.cell : t.bar}`} />
    </div>
  );
}

/** Notifications page skeleton: header + filter row + dense hairline rows. */
export function NotificationsSkeleton({ boot = false }) {
  const t = tone(boot);
  return (
    <div aria-busy="true" data-testid="notifications-skeleton" className={`border ${t.cell}`}>
      <div className={`flex items-center gap-2 border-b px-3 py-2.5 sm:px-4`}>
        <Bar t={t} className="h-5 w-36" />
        <span className="ms-auto"><Bar t={t} className="h-7 w-28" /></span>
      </div>
      <div className={`flex gap-1.5 border-b px-3 py-2 sm:px-4`}>
        {[72, 96, 84, 88].map((w, i) => (
          <span key={i} aria-hidden="true" style={{ width: w }} className={`h-6 animate-pulse rounded-full ${t.bar}`} />
        ))}
      </div>
      <div>
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} aria-hidden="true" className={`flex items-center gap-3 border-b px-3 py-3 last:border-b-0 sm:px-4`}>
            <span className={`h-8 w-8 shrink-0 animate-pulse rounded-full ${t.bar}`} />
            <span className="min-w-0 flex-1 space-y-1.5">
              <Bar t={t} className="h-3 w-2/5" />
              <Bar t={t} className="h-3 w-3/5" />
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Settings skeleton (loading-review2): settings used the generic
 * 4-cards+panel shape, which matches no settings page — the layout
 * jump on every first Settings tap. Settings is a rail + dense
 * hairline-divided setting rows (no floating cards, no gaps), so the
 * skeleton is exactly that: title row, then full-width rows split by
 * hairlines, control-shaped bars at the row end.
 */
export function SettingsSkeleton({ boot = false }) {
  const t = tone(boot);
  return (
    <div aria-busy="true" data-testid="settings-skeleton" className={boot ? "" : t.page}>
      <div className={`flex items-center gap-3 border-b px-3.5 py-3 ${boot ? "border-transparent" : "border-border"} ${t.cell}`}>
        <Bar t={t} className="h-6 w-40" />
        <Bar t={t} className="ms-auto h-8 w-56 max-w-[50%] rounded-full" />
      </div>
      <div className={`grid gap-5`}>
        {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => (
          <div
            key={i}
            aria-hidden="true"
            className={`flex min-h-[52px] items-center gap-3 px-3.5 py-2.5 ${t.cell}`}
          >
            <div className="min-w-0 flex-1">
              <Bar t={t} className="h-3.5 w-44 max-w-[70%]" />
              <Bar t={t} className="mt-1.5 h-3 w-64 max-w-[85%]" />
            </div>
            <Bar t={t} className="h-8 w-28 shrink-0 rounded-lg" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Inbox skeleton: conversation list + chat pane + channel rail, never KPI cards. */
export function InboxSkeleton({ boot = false }) {
  const t = tone(boot);
  return (
    <div aria-busy="true" data-testid="inbox-skeleton" className="grid h-full min-h-[420px] grid-cols-1 overflow-hidden lg:grid-cols-[350px_minmax(0,1fr)_64px]">
      <div aria-hidden="true" className={`min-w-0 border-e p-4 ${boot ? t.cell : "bg-card"}`}>
        <Bar t={t} className="h-5 w-32" />
        <Bar t={t} className="mt-4 h-9 w-full rounded-full" />
        <div className="mt-4 space-y-1">
          {Array.from({ length: 7 }, (_, i) => (
            <div key={i} className="flex items-center gap-3 px-2 py-2.5">
              <span className={`h-11 w-11 shrink-0 animate-pulse rounded-full ${t.bar}`} />
              <span className="min-w-0 flex-1 space-y-2">
                <Bar t={t} className="h-3.5 w-2/3" />
                <Bar t={t} className="h-3 w-1/2" />
              </span>
            </div>
          ))}
        </div>
      </div>
      <div aria-hidden="true" className={`hidden min-w-0 flex-col p-4 lg:flex ${boot ? t.cell : "bg-card"}`}>
        <div className="flex items-center gap-3 border-b pb-3">
          <span className={`h-10 w-10 animate-pulse rounded-full ${t.bar}`} />
          <Bar t={t} className="h-4 w-40" />
        </div>
        <div className="flex-1 space-y-3 py-6">
          <Bar t={t} className="h-10 w-1/2 rounded-2xl" />
          <Bar t={t} className="ms-auto h-10 w-2/5 rounded-2xl" />
          <Bar t={t} className="h-10 w-1/3 rounded-2xl" />
        </div>
        <Bar t={t} className="h-11 w-full rounded-full" />
      </div>
      <div aria-hidden="true" className={`hidden flex-col items-center gap-3 border-s py-3 lg:flex ${boot ? t.cell : "bg-card"}`}>
        {Array.from({ length: 7 }, (_, i) => (
          <span key={i} className="flex w-[60px] flex-col items-center gap-1 py-2">
            <span className={`h-[18px] w-[18px] animate-pulse rounded ${t.bar}`} />
            <span className={`h-2.5 w-10 animate-pulse rounded ${t.bar}`} />
          </span>
        ))}
      </div>
    </div>
  );
}

/** The skeleton for a pathname: page-matched where one exists. */
export function RoutePageSkeleton({ pathname, boot = false }) {
  if (pathname === "/analytics" || pathname?.startsWith("/analytics/")) {
    return <AnalyticsSkeleton boot={boot} />;
  }
  if (pathname === "/dashboard") return <DashboardSkeleton boot={boot} />;
  if (pathname === "/settings" || pathname?.startsWith("/settings/")) {
    return <SettingsSkeleton boot={boot} />;
  }
  if (pathname === "/notifications") return <NotificationsSkeleton boot={boot} />;
  if (pathname === "/inbox" || pathname?.startsWith("/instagram") || pathname?.startsWith("/facebook")) {
    return <InboxSkeleton boot={boot} />;
  }
  return <GenericSkeleton boot={boot} />;
}
