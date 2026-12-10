import React from "react";
import ApparelPulse from "./components/ApparelPulse";
import ApparelNeedsAttention from "./components/ApparelNeedsAttention";
import ApparelSalesPerformance from "./components/ApparelSalesPerformance";
import ApparelInventorySnapshot from "./components/ApparelInventorySnapshot";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import useSalesStats from "@/hooks/useSalesStats";

/**
 * لوحة تحكم تطبيق قطاع الملابس والأزياء المستقلة والشاملة.
 * تحتوي على كافة المؤشرات والعمليات ونقاط البيع الخاصة بمتاجر الملابس حصراً.
 */
export default function ApparelDashboard() {
  const live = useSalesStats();

  // A refused workspace scope renders ONE picker state instead of the same
  // 403 on every card below (each card reads the same hook and would show
  // its own copy of the failure).
  if (live?.workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={live.retryDashboard} />;
  }

  return (
    <div className="animate-fade-in grid h-full grid-rows-[auto_auto_auto_minmax(0,1fr)] gap-5" data-testid="apparel-dashboard">
      <h1 className="text-xl font-bold">لوحة تحكم متجر الملابس <span className="text-sm font-normal text-muted-foreground">— آخر 30 يوماً</span></h1>
      {/* Apparel KPIs (Pulse) */}
      <ApparelPulse />

      {/* Apparel Action Items (Needs Attention) */}
      <ApparelNeedsAttention />

      {/* Apparel Analytics & Inventory Matrix Grid */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2 min-h-0">
          <ApparelSalesPerformance />
        </div>
        <div className="xl:col-span-1 min-h-0">
          <ApparelInventorySnapshot />
        </div>
      </div>
    </div>
  );
}
