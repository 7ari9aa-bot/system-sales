import React from "react";
import { Boxes, PackageX, AlertTriangle } from "lucide-react";
import { SectionCard } from "@/components/dashboard/ui";
import { useT } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";

/** لمحة المخزون — بطاقة مدمجة تناسب عمود واحد. ثلاثة أرقام حقيقية
 *  من read model السيرفر: منتجات نشطة، مخزون منخفض، نفد المخزون. */
export function InventorySnapshot() {
  const t = useT();
  const live = useSalesStats();
  return (
    <SectionCard
      title={
        <span className="flex items-center gap-[3px]">
          <Boxes className="h-4 w-4 text-muted-foreground" />
          {t("home.inventorySnapshot.title")}
        </span>
      }
      action={t("common.review")}
      actionTo="/cashier/inventory"
      className="h-full"
    >
      <div className="mt-1 divide-y divide-border">
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-[3px] text-[13px] text-muted-foreground">
            <Boxes className="h-4 w-4 text-muted-foreground" />
            {t("inventory.active")}
          </div>
          <span className="font-display text-[18px] font-semibold tabular-nums" data-testid="inventory-active">
            {live ? (live.activeProducts ?? "—") : "…"}
          </span>
        </div>
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-[3px] text-[13px] text-muted-foreground">
            <AlertTriangle className="h-4 w-4 text-warning" />
            {t("inventory.low")}
          </div>
          <span className="font-display text-[18px] font-semibold tabular-nums" data-testid="inventory-low">
            {live ? (live.lowStock ?? "—") : "…"}
          </span>
        </div>
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-[3px] text-[13px] text-muted-foreground">
            <PackageX className="h-4 w-4 text-destructive" />
            {t("inventory.out")}
          </div>
          <span className="font-display text-[18px] font-semibold tabular-nums" data-testid="inventory-out">
            {live ? (live.outOfStock ?? "—") : "…"}
          </span>
        </div>
      </div>
    </SectionCard>
  );
}
