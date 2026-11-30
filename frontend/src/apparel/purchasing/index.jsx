import React, { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const PurchasesListPage = lazy(() => import("./pages/PurchasesListPage"));
const PurchaseCreatePage = lazy(() => import("./pages/PurchaseCreatePage"));
const SuppliersListPage = lazy(() => import("./pages/SuppliersListPage"));
const PurchasingSettingsPanel = lazy(() => import("./settings/PurchasingSettingsPanel"));

export { PurchasingSettingsPanel };

/**
 * غلاف مشتريات وتوريدات الملابس الموحد (Apparel Purchasing Envelope)
 * يجمع أوامر التوريد، مصانع وورش الملابس، استلام الشحنات وتغذية المخزون وإعدادات التوريد.
 */
export default function ApparelPurchasingApp() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Routes>
        <Route index element={<PurchasesListPage />} />
        <Route path="new" element={<PurchaseCreatePage />} />
        <Route path="suppliers" element={<SuppliersListPage />} />
        <Route path="settings" element={<PurchasingSettingsPanel />} />
        <Route path="*" element={<Navigate to="" replace />} />
      </Routes>
    </Suspense>
  );
}
