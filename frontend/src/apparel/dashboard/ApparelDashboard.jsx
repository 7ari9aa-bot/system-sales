import React from "react";
import ApparelPulse from "./components/ApparelPulse";
import ApparelNeedsAttention from "./components/ApparelNeedsAttention";
import ApparelSalesPerformance from "./components/ApparelSalesPerformance";
import ApparelInventorySnapshot from "./components/ApparelInventorySnapshot";
import ApparelLaunchpad from "@/components/dashboard/sections/ApparelLaunchpad";

/**
 * لوحة تحكم تطبيق قطاع الملابس والأزياء المستقلة والشاملة.
 * تحتوي على كافة المؤشرات والعمليات ونقاط البيع الخاصة بمتاجر الملابس حصراً.
 */
export default function ApparelDashboard() {
  return (
    <div className="space-y-4 animate-fade-in xl:space-y-5" data-testid="apparel-dashboard">
      {/* Apparel Sector Operations Launchpad */}
      <ApparelLaunchpad />

      {/* Apparel KPIs (Pulse) */}
      <ApparelPulse />

      {/* Apparel Action Items (Needs Attention) */}
      <ApparelNeedsAttention />

      {/* Apparel Analytics & Inventory Matrix Grid */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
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
