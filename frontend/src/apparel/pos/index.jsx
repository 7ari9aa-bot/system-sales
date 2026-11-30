import React, { lazy, Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const PosSalePage = lazy(() => import("./pages/PosSalePage"));
const PosShiftsPage = lazy(() => import("./pages/PosShiftsPage"));
const PosReturnsPage = lazy(() => import("./pages/PosReturnsPage"));
const PosSettingsPanel = lazy(() => import("./settings/PosSettingsPanel"));

export { PosSettingsPanel };

/**
 * غلاف كاشير الملابس الموحد (Apparel POS Router)
 * يجمع كل وظائف الكاشير وإعداداته في غلاف واحد منظم
 */
export default function ApparelPosApp() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Routes>
        <Route index element={<PosSalePage />} />
        <Route path="shifts" element={<PosShiftsPage />} />
        <Route path="returns" element={<PosReturnsPage />} />
        <Route path="settings" element={<PosSettingsPanel />} />
        <Route path="*" element={<Navigate to="" replace />} />
      </Routes>
    </Suspense>
  );
}
