import React, { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const InventoryBalancesPage = lazy(() => import("./pages/InventoryBalancesPage"));
const StocktakePage = lazy(() => import("./pages/StocktakePage"));
const StockTransfersPage = lazy(() => import("./pages/StockTransfersPage"));
const InventorySettingsPanel = lazy(() => import("./settings/InventorySettingsPanel"));

export { InventorySettingsPanel };

/**
 * غلاف مخزون الملابس الموحد (Apparel Inventory Envelope)
 * يجمع أرصدة المقاسات والألوان، الجرد الفعلي بالباركود، التحويلات المخزنية وإعدادات المخزون.
 */
export default function ApparelInventoryApp() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Routes>
        <Route index element={<InventoryBalancesPage />} />
        <Route path="stocktake" element={<StocktakePage />} />
        <Route path="transfers" element={<StockTransfersPage />} />
        <Route path="settings" element={<InventorySettingsPanel />} />
        <Route path="*" element={<Navigate to="" replace />} />
      </Routes>
    </Suspense>
  );
}
