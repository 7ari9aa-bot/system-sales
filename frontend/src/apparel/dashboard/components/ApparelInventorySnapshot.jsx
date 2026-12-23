import React from "react";
import { Link } from "react-router-dom";
import { Shirt, PackageX, AlertTriangle, ArrowLeft, ArrowRight, Barcode } from "lucide-react";
import { DashSection, DASH_FOCUS } from "@/components/dashboard/DashCard";
import "@/components/ds/ds.css";
import { useI18n } from "@/lib/i18n";
import useSalesStats from "@/hooks/useSalesStats";

export default function ApparelInventorySnapshot() {
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const live = useSalesStats();

  return (
    <DashSection
      title={
        <span className="flex items-center gap-3">
          <Shirt className="h-4 w-4 text-[var(--ds-action-soft-ink)]" aria-hidden="true" />
          <span>{isRtl ? "المخزون" : "Inventory"}</span>
        </span>
      }
      action={isRtl ? "إدارة المخزون" : "Manage Inventory"}
      actionTo="/cashier/inventory"
      className="h-full flex flex-col justify-between"
    >
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="mt-1 flex flex-1 flex-col divide-y divide-[var(--ds-line)]">
          {/* Active SKUs / Sizes */}
          <Link
            to="/cashier/products"
            className={`group flex flex-1 items-center justify-between rounded-lg px-2 py-2.5 transition-colors hover:bg-[var(--ds-surface-subtle)] ${DASH_FOCUS}`}
          >
            <div className="flex items-center gap-3 text-[13px] text-[var(--ds-ink-muted)] group-hover:text-[var(--ds-ink)]">
              <Shirt className="h-4 w-4" aria-hidden="true" />
              <span>{isRtl ? "منتجات نشطة" : "Active products"}</span>
            </div>
            <span
              className="text-[17px] font-semibold tabular-nums"
              data-testid="apparel-inventory-active"
            >
              {live ? (live.activeProducts ?? "—") : "…"}
            </span>
          </Link>

          {/* Low Stock Sizes */}
          <Link
            to="/cashier/inventory?status=low"
            className={`group flex flex-1 items-center justify-between rounded-lg bg-[var(--ds-warning-soft)] px-2 py-2.5 transition-colors hover:bg-[var(--ds-surface-subtle)] ${DASH_FOCUS}`}
          >
            <div className="flex items-center gap-3 text-[13px] font-medium text-[var(--ds-warning)]">
              <AlertTriangle className="h-4 w-4" aria-hidden="true" />
              <span>{isRtl ? "مقاسات أوشكت على النفاد" : "Variants running low"}</span>
            </div>
            <span
              className="text-[17px] font-semibold tabular-nums text-[var(--ds-warning)]"
              data-testid="apparel-inventory-low"
            >
              {live ? (live.lowStock ?? "—") : "…"}
            </span>
          </Link>

          {/* Out of Stock Sizes */}
          <Link
            to="/cashier/inventory?status=out"
            className={`group flex flex-1 items-center justify-between rounded-lg bg-[var(--ds-danger-soft)] px-2 py-2.5 transition-colors hover:bg-[var(--ds-surface-subtle)] ${DASH_FOCUS}`}
          >
            <div className="flex items-center gap-3 text-[13px] font-medium text-[var(--ds-danger)]">
              <PackageX className="h-4 w-4" aria-hidden="true" />
              <span>{isRtl ? "مقاسات نفدت" : "Variants out of stock"}</span>
            </div>
            <span
              className="text-[17px] font-semibold tabular-nums text-[var(--ds-danger)]"
              data-testid="apparel-inventory-out"
            >
              {live ? (live.outOfStock ?? "—") : "…"}
            </span>
          </Link>
        </div>
      </div>

      <div className="mt-4 border-t border-[var(--ds-line)] pt-3">
        <Link
          to="/cashier/labels"
          className={`ds-btn ds-btn--secondary w-full justify-between ${DASH_FOCUS}`}
        >
          <span className="flex items-center gap-3">
            <Barcode className="w-3.5 h-3.5" />
            <span>{isRtl ? "طباعة ملصقات الباركود للمقاسات" : "Print Size Barcode Labels"}</span>
          </span>
          {isRtl ? <ArrowLeft className="w-3.5 h-3.5" /> : <ArrowRight className="w-3.5 h-3.5" />}
        </Link>
      </div>
    </DashSection>
  );
}
