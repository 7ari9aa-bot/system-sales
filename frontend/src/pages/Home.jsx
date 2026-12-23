import React from "react";
import ApparelDashboard from "@/apparel/dashboard/ApparelDashboard";
import BusinessPulse from "@/components/dashboard/sections/BusinessPulse";
import NeedsAttention from "@/components/dashboard/sections/NeedsAttention";
import SalesPerformance from "@/components/dashboard/sections/SalesPerformance";
import { InventorySnapshot } from "@/components/dashboard/sections/Snapshots";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import useSalesStats from "@/hooks/useSalesStats";
import { useActiveSector } from "@/hooks/useActiveSector";
import { useAuth } from "@/lib/AuthContext";
import { DashSkeleton } from "@/components/dashboard/DashCard";
import { useT } from "@/lib/i18n";
import "@/components/ds/ds.css";

/**
 * الداشبورد الرئيسية — تتكيف وتتحول بالكامل إلى لوحة تحكم التطبيق المفعّل للمتجر.
 * التطبيق المعتمد حالياً هو تطبيق الملابس: فتكون الداشبورد بالكامل مخصصة لقطاع الملابس ومكوناتها التخصصية.
 */
export default function Home() {
  const t = useT();
  const { user, isLoadingAuth } = useAuth();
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
  // While the session loads the sector is unknown: skeleton, never a flash
  // of the apparel dashboard for a non-apparel account (A38).
  if (isLoadingAuth || !user) {
    return (
      <div className="space-y-4" role="status" aria-busy="true" aria-label={t("home.loading", "Loading the dashboard…")}>
        <DashSkeleton className="h-7 w-56" />
        <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
          {[0, 1, 2, 3, 4].map((i) => <DashSkeleton key={i} className="h-28" />)}
        </div>
        <DashSkeleton className="h-64" />
      </div>
    );
  }

  if (sector === "apparel" || sector === "general") {
    return <ApparelDashboard />;
  }

  // Fallback لأي قطاع مستقبلي
  return (
    <div className="animate-fade-in grid h-full min-w-0 grid-rows-[auto_auto_minmax(0,1fr)] gap-4">
      <h1 className="sr-only">لوحة التحكم — آخر 30 يومًا</h1>
      <BusinessPulse />
      <NeedsAttention />
      <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-3">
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
