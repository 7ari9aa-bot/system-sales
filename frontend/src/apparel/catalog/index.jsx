import React, { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const CatalogListPage = lazy(() => import("./pages/CatalogListPage"));
const ProductCreatePage = lazy(() => import("./pages/ProductCreatePage"));
const ProductEditPage = lazy(() => import("./pages/ProductEditPage"));
const CatalogSettingsPanel = lazy(() => import("./settings/CatalogSettingsPanel"));

export { CatalogSettingsPanel };

/**
 * غلاف كتالوج الملابس الموحد (Apparel Catalog Envelope)
 * يجمع إدارة الموديلات، مصفوفة المقاسات والألوان، وطباعة الباركودات وإعدادات الكتالوج.
 */
export default function ApparelCatalogApp() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Routes>
        <Route index element={<CatalogListPage />} />
        <Route path="new" element={<ProductCreatePage />} />
        <Route path="settings" element={<CatalogSettingsPanel />} />
        <Route path=":productId" element={<ProductEditPage />} />
        <Route path="*" element={<Navigate to="" replace />} />
      </Routes>
    </Suspense>
  );
}
