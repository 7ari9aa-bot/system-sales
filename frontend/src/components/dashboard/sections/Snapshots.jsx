import React from "react";
import { Boxes, PackageX, AlertTriangle } from "lucide-react";
import { DashSection } from "@/components/dashboard/DashCard";
import "@/components/ds/ds.css";
import { useT } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";

/** لمحة المخزون — بطاقة مدمجة تناسب عمود واحد. ثلاثة أرقام حقيقية
 *  من read model السيرفر: منتجات نشطة، مخزون منخفض، نفد المخزون. */
export function InventorySnapshot() {
  const t = useT();
  const live = useSalesStats();
  return (
    <DashSection
      title={
        <span className="flex items-center gap-3">
          <Boxes className="h-4 w-4 text-[var(--ds-ink-muted)]" aria-hidden="true" />
          {t("home.inventorySnapshot.title")}
        </span>
      }
      action={t("common.review")}
      actionTo="/cashier/inventory"
      className="h-full"
    >
      <div className="mt-1 divide-y divide-[var(--ds-line)]">
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-3 text-[13px] text-[var(--ds-ink-muted)]">
            <Boxes className="h-4 w-4" aria-hidden="true" />
            {t("inventory.active")}
          </div>
          <span className="text-[18px] font-semibold tabular-nums" data-testid="inventory-active">
            {live ? (live.activeProducts ?? "—") : "…"}
          </span>
        </div>
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-3 text-[13px] text-[var(--ds-ink-muted)]">
            <AlertTriangle className="h-4 w-4 text-[var(--ds-warning)]" aria-hidden="true" />
            {t("inventory.low")}
          </div>
          <span className="text-[18px] font-semibold tabular-nums" data-testid="inventory-low">
            {live ? (live.lowStock ?? "—") : "…"}
          </span>
        </div>
        <div className="flex items-center justify-between px-1 py-2.5">
          <div className="flex items-center gap-3 text-[13px] text-[var(--ds-ink-muted)]">
            <PackageX className="h-4 w-4 text-[var(--ds-danger)]" aria-hidden="true" />
            {t("inventory.out")}
          </div>
          <span className="text-[18px] font-semibold tabular-nums" data-testid="inventory-out">
            {live ? (live.outOfStock ?? "—") : "…"}
          </span>
        </div>
      </div>
    </DashSection>
  );
}
