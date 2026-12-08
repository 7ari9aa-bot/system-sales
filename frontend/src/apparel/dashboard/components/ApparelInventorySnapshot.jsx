import React from "react";
import { Link } from "react-router-dom";
import { Shirt, PackageX, AlertTriangle, ArrowLeft, ArrowRight, Barcode } from "lucide-react";
import { SectionCard } from "@/components/dashboard/ui";
import { useI18n } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";

export default function ApparelInventorySnapshot() {
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const live = useSalesStats();

  return (
    <SectionCard
      title={
        <span className="flex items-center gap-2">
          <Shirt className="h-4 w-4 text-blue-600 dark:text-blue-400" />
          <span>{isRtl ? "مخزون المقاسات والألوان" : "Variant Matrix Stock"}</span>
        </span>
      }
      action={isRtl ? "إدارة المخزون" : "Manage Inventory"}
      actionTo="/cashier/inventory"
      className="h-full flex flex-col justify-between"
    >
      <div>
        {live?.dashboardError && (
          <div
            role="alert"
            className="mb-2 flex items-center justify-between gap-2 text-[11.5px] text-destructive"
          >
            <span>{live.dashboardError}</span>
            <button
              type="button"
              onClick={live.retryDashboard}
              className="shrink-0 underline"
            >
              {isRtl ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        )}

        <div className="space-y-2.5 mt-1">
          {/* Active SKUs / Sizes */}
          <Link
            to="/cashier/products"
            className="group flex items-center justify-between rounded-xl border border-border bg-card hover:bg-accent/30 p-3 transition-colors"
          >
            <div className="flex items-center gap-2.5 text-[12.5px] text-muted-foreground group-hover:text-foreground">
              <Shirt className="h-4 w-4 text-blue-500" />
              <span>{isRtl ? "موديلات ومقاسات نشطة" : "Active Sizes & SKUs"}</span>
            </div>
            <span
              className="font-display text-[17px] font-semibold tabular-nums text-foreground"
              data-testid="apparel-inventory-active"
            >
              {live ? (live.activeProducts ?? "—") : "…"}
            </span>
          </Link>

          {/* Low Stock Sizes */}
          <Link
            to="/cashier/inventory?status=low"
            className="group flex items-center justify-between rounded-xl border border-warning/30 bg-warning/5 hover:bg-warning/10 p-3 transition-colors"
          >
            <div className="flex items-center gap-2.5 text-[12.5px] text-warning">
              <AlertTriangle className="h-4 w-4 text-warning" />
              <span>{isRtl ? "تركيبات قاربت على النفاد" : "Low Stock Combinations"}</span>
            </div>
            <span
              className="font-display text-[17px] font-semibold tabular-nums text-warning"
              data-testid="apparel-inventory-low"
            >
              {live ? (live.lowStock ?? "—") : "…"}
            </span>
          </Link>

          {/* Out of Stock Sizes */}
          <Link
            to="/cashier/inventory?status=out"
            className="group flex items-center justify-between rounded-xl border border-destructive/30 bg-destructive/5 hover:bg-destructive/10 p-3 transition-colors"
          >
            <div className="flex items-center gap-2.5 text-[12.5px] text-destructive">
              <PackageX className="h-4 w-4 text-destructive" />
              <span>{isRtl ? "تركيبات نفدت من الفروع" : "Out of Stock Combinations"}</span>
            </div>
            <span
              className="font-display text-[17px] font-semibold tabular-nums text-destructive"
              data-testid="apparel-inventory-out"
            >
              {live ? (live.outOfStock ?? "—") : "…"}
            </span>
          </Link>
        </div>
      </div>

      <div className="mt-4 pt-3 border-t border-border/50">
        <Link
          to="/cashier/labels"
          className="flex items-center justify-between px-3 py-2 rounded-lg bg-blue-500/10 hover:bg-blue-500/15 border border-blue-500/20 text-xs font-semibold text-blue-600 dark:text-blue-400 transition-colors"
        >
          <span className="flex items-center gap-1.5">
            <Barcode className="w-3.5 h-3.5" />
            <span>{isRtl ? "طباعة ملصقات الباركود للمقاسات" : "Print Size Barcode Labels"}</span>
          </span>
          {isRtl ? <ArrowLeft className="w-3.5 h-3.5" /> : <ArrowRight className="w-3.5 h-3.5" />}
        </Link>
      </div>
    </SectionCard>
  );
}
