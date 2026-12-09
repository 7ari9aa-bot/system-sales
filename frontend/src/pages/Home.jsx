import React from "react";
import ApparelDashboard from "@/apparel/dashboard/ApparelDashboard";
import BusinessPulse from "@/components/dashboard/sections/BusinessPulse";
import NeedsAttention from "@/components/dashboard/sections/NeedsAttention";
import SalesPerformance from "@/components/dashboard/sections/SalesPerformance";
import { InventorySnapshot } from "@/components/dashboard/sections/Snapshots";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import useSalesStats from "@/hooks/useSalesStats";
import { useActiveSector } from "@/hooks/useActiveSector";

/**
 * الداشبورد الرئيسية — تتكيف وتتحول بالكامل إلى لوحة تحكم التطبيق المفعّل للمتجر.
 * التطبيق المعتمد حالياً هو تطبيق الملابس: فتكون الداشبورد بالكامل مخصصة لقطاع الملابس ومكوناتها التخصصية.
 */
export default function Home() {
  const { sector } = useActiveSector();
  const live = useSalesStats();
  const isFallback = Boolean(sector) && sector !== "apparel" && sector !== "general";

  // Same single picker state as ApparelDashboard, for the non-apparel
  // fallback below (its cards read the same hook and would each repeat the
  // 403). The apparel path checks the flag itself inside ApparelDashboard.
  if (isFallback && live?.workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={live.retryDashboard} />;
  }

  // The active app's vertical decides the dashboard (useActiveSector reads
  // the app entity, never tenants[0]). Apparel is the one vertical
  // dashboard built so far; "general" is the pre-vertical default, which
  // the apparel pack serves. Every other vertical lands on the generic
  // fallback until its own dashboard is built — never on apparel.
  if (sector === "apparel" || sector === "general") {
    return <ApparelDashboard />;
  }

  // Fallback لأي قطاع مستقبلي
  return (
    <div className="animate-fade-in -mx-4 -mt-5 grid gap-px border-b border-border bg-border sm:-mx-6 lg:-ml-8 lg:-mr-24 lg:-mt-6">
      <BusinessPulse />
      <NeedsAttention />
      <div className="grid grid-cols-1 gap-px bg-border xl:grid-cols-3">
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
