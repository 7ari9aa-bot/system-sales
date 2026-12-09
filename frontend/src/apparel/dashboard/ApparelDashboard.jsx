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
    <div className="animate-fade-in -mx-4 -mt-5 grid gap-px border-b border-border bg-border sm:-mx-6 lg:-ml-8 lg:-mr-24 lg:-mt-6" data-testid="apparel-dashboard">
      <h1 className="sr-only">لوحة تحكم متجر الملابس — آخر 30 يوماً</h1>
      {/* Apparel KPIs (Pulse) */}
      <ApparelPulse />

      {/* Apparel Action Items (Needs Attention) */}
      <ApparelNeedsAttention />

      {/* Apparel Analytics & Inventory Matrix Grid */}
      <div className="grid grid-cols-1 gap-px bg-border xl:grid-cols-3">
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
