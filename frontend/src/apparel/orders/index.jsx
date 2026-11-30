import React, { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const OrdersListPage = lazy(() => import("./pages/OrdersListPage"));
const OrderDetailPage = lazy(() => import("./pages/OrderDetailPage"));
const OrdersSettingsPanel = lazy(() => import("./settings/OrdersSettingsPanel"));

export { OrdersSettingsPanel };

/**
 * غلاف طلبات ومبيعات الملابس الموحد (Apparel Orders Envelope)
 * يجمع سجل الطلبات، تتبع حالات الشحن والتسليم، وتفاصيل المقاسات والألوان وإعدادات الطلبات.
 */
export default function ApparelOrdersApp() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Routes>
        <Route index element={<OrdersListPage />} />
        <Route path="settings" element={<OrdersSettingsPanel />} />
        <Route path=":orderId" element={<OrderDetailPage />} />
        <Route path="*" element={<Navigate to="" replace />} />
      </Routes>
    </Suspense>
  );
}
