import React from "react";
import BusinessPulse from "@/components/dashboard/sections/BusinessPulse";
import NeedsAttention from "@/components/dashboard/sections/NeedsAttention";
import SalesPerformance from "@/components/dashboard/sections/SalesPerformance";
import { InventorySnapshot } from "@/components/dashboard/sections/Snapshots";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import useSalesStats, { SalesStatsProvider } from "@/hooks/useSalesStats";

/**
 * Non-apparel fallback dashboard, lazy-loaded from Home.jsx: the apparel
 * homepage (the only built vertical) must not download these sections —
 * or fire their /analytics/dashboard + overview reads — to paint.
 * The provider lives here, not in the shell, for the same reason.
 */
function GenericDashboardInner() {
  const live = useSalesStats();
  if (live?.workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={live.retryDashboard} />;
  }
  return (
    <div className="animate-fade-in grid h-full grid-rows-[auto_auto_minmax(0,1fr)] gap-5">
      <h1 className="sr-only">لوحة التحكم — آخر 30 يومًا</h1>
      <BusinessPulse />
      <NeedsAttention />
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2 min-h-0">
          <SalesPerformance />
        </div>
        <div className="xl:col-span-1 min-h-0">
          <InventorySnapshot />
        </div>
      </div>
    </div>
  );
}

export default function GenericDashboard() {
  return (
    <SalesStatsProvider enabled>
      <GenericDashboardInner />
    </SalesStatsProvider>
  );
}
