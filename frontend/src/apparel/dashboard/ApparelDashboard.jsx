import React from "react";
import ApparelPulse from "./components/ApparelPulse";
import ApparelNeedsAttention from "./components/ApparelNeedsAttention";
import ApparelSalesPerformance from "./components/ApparelSalesPerformance";
import ApparelInventorySnapshot from "./components/ApparelInventorySnapshot";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import useSalesStats from "@/hooks/useSalesStats";
import { useI18n, useT } from "@/lib/i18n";

/**
 * لوحة تحكم تطبيق قطاع الملابس والأزياء المستقلة والشاملة.
 * تحتوي على كافة المؤشرات والعمليات ونقاط البيع الخاصة بمتاجر الملابس حصراً.
 */
export default function ApparelDashboard() {
  const live = useSalesStats();
  const t = useT();
  const { lang } = useI18n();
  const isRtl = lang !== "en";

  // A refused workspace scope renders ONE picker state instead of the same
  // 403 on every card below (each card reads the same hook and would show
  // its own copy of the failure).
  if (live?.workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={live.retryDashboard} />;
  }

  return (
    // The shell stays LTR (middle direction); the dashboard content reads
    // in the UI language, so KPI order/titles/rows start at the right in
    // Arabic instead of two directions on one page (live 2026-12-11).
    <div dir={isRtl ? "rtl" : "ltr"} className="animate-fade-in flex h-full flex-col gap-5 text-start" data-testid="apparel-dashboard">
      <h1 className="text-xl font-bold">{t("home.apparelDashboard.title")} <span className="text-sm font-normal text-muted-foreground">— {t("home.apparelDashboard.period")}</span></h1>
      {/* Apparel KPIs (Pulse) */}
      <ApparelPulse />

      {/* Apparel Action Items (Needs Attention) */}
      <ApparelNeedsAttention />

      {/* Apparel Analytics & Inventory Matrix Grid */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-5 xl:grid-cols-3">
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
