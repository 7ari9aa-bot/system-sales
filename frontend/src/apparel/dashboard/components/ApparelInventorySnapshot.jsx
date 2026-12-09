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
        <span className="flex items-center gap-[3px]">
          <Shirt className="h-4 w-4 text-blue-600 dark:text-blue-400" />
          <span>{isRtl ? "المخزون" : "Inventory"}</span>
        </span>
      }
      action={isRtl ? "إدارة المخزون" : "Manage Inventory"}
      actionTo="/cashier/inventory"
      className="h-full flex flex-col justify-between"
    >
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="mt-1 flex flex-1 flex-col divide-y divide-border">
          {/* Active SKUs / Sizes */}
          <Link
            to="/cashier/products"
            className="group flex flex-1 items-center justify-between px-1 py-2.5 transition-colors hover:bg-accent/30"
          >
            <div className="flex items-center gap-[3px] text-[12.5px] text-muted-foreground group-hover:text-foreground">
              <Shirt className="h-4 w-4 text-blue-500" />
              <span>{isRtl ? "منتجات نشطة" : "Active products"}</span>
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
            className="group flex flex-1 items-center justify-between bg-warning/5 px-1 py-2.5 transition-colors hover:bg-warning/10"
          >
            <div className="flex items-center gap-[3px] text-[12.5px] text-warning">
              <AlertTriangle className="h-4 w-4 text-warning" />
              <span>{isRtl ? "مقاسات قربت تخلص" : "Variants running low"}</span>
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
            className="group flex flex-1 items-center justify-between bg-destructive/5 px-1 py-2.5 transition-colors hover:bg-destructive/10"
          >
            <div className="flex items-center gap-[3px] text-[12.5px] text-destructive">
              <PackageX className="h-4 w-4 text-destructive" />
              <span>{isRtl ? "مقاسات نفدت" : "Variants out of stock"}</span>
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
          <span className="flex items-center gap-[3px]">
            <Barcode className="w-3.5 h-3.5" />
            <span>{isRtl ? "طباعة ملصقات الباركود للمقاسات" : "Print Size Barcode Labels"}</span>
          </span>
          {isRtl ? <ArrowLeft className="w-3.5 h-3.5" /> : <ArrowRight className="w-3.5 h-3.5" />}
        </Link>
      </div>
    </SectionCard>
  );
}
