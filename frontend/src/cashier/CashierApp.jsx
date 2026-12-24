import { lazy, Suspense, useState } from "react";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { Toaster } from "@/cashier/components/ui/sonner";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";
import "./cashier.css";
import { useOptionalLang } from "@/lib/i18n";
import { useTheme } from "@/lib/themeContext";
import { CashierPortalProvider } from "@/cashier/lib/cashierPortal";

// كل صفحات الكاشير تُحمَّل عند الطلب حتى لا تثقل باقي النظام.
const Page0 = lazy(() => import("./routes/_authed/activity-log.jsx"));
const Page1 = lazy(() => import("./routes/_authed/exchanges.index.jsx"));
const Page2 = lazy(() => import("./routes/_authed/exchanges.log.jsx"));
const Page3 = lazy(() => import("./routes/_authed/expenses.jsx"));
const Page4 = lazy(() => import("./routes/_authed/inventory.index.jsx"));
const Page5 = lazy(() => import("./routes/_authed/inventory.movements.jsx"));
const Page6 = lazy(() => import("./routes/_authed/inventory.stocktake.jsx"));
const PageImport = lazy(() => import("./routes/_authed/inventory.import.jsx"));
const PageWarehouses = lazy(() => import("./routes/_authed/inventory.warehouses.jsx"));
const PageReplenishment = lazy(() => import("./routes/_authed/inventory.replenishment.jsx"));
const Page7 = lazy(() => import("./routes/_authed/labels.jsx"));
const Page8 = lazy(() => import("./routes/_authed/pos.jsx"));
const Page9 = lazy(() => import("./routes/_authed/products.$productId.edit.jsx"));
const Page10 = lazy(() => import("./routes/_authed/products.index.jsx"));
const Page11 = lazy(() => import("./routes/_authed/products.new.jsx"));
const Page12 = lazy(() => import("./routes/_authed/purchases.jsx"));
const Page13 = lazy(() => import("./routes/_authed/reports.jsx"));
const Page14 = lazy(() => import("./routes/_authed/returns.index.jsx"));
const Page15 = lazy(() => import("./routes/_authed/returns.log.jsx"));
const Page16 = lazy(() => import("./routes/_authed/sales.$invoiceId.jsx"));
const Page17 = lazy(() => import("./routes/_authed/sales.index.jsx"));
const Page19 = lazy(() => import("./routes/_authed/shifts.jsx"));
const Page20 = lazy(() => import("./routes/_authed/supplier-returns.jsx"));
const Page21 = lazy(() => import("./routes/_authed/suppliers.jsx"));

// شاشات العمل: ارتفاعها ارتفاع الشاشة والصفحة لا تتمرّر، الجداول فقط تتمرّر داخليًا.
// المرتجع والاستبدال منها بقرار حامد: الجدولان جنب بعض من 1024px، الصفحة تملأ الشاشة،
// وكل جدول سكروله الداخلي، والبحث والإجماليات وأزرار الإتمام ظاهرة دائماً.
const WORK_SURFACE = /^\/cashier\/(pos|purchases|returns|exchanges)\/?$/;

function CashierLayout() {
  const { pathname } = useLocation();
  const dir = useOptionalLang() === "ar" ? "rtl" : "ltr";
  const fixed = WORK_SURFACE.test(pathname);
  // الكاشير بيتبع ثيم النظام المحسوم: داكن → cashier-dark (توكنز cashier.css)،
  // وأصناف Tailwind `dark:` تفضل مقفولة جوه الجزيرة (index.css custom variant).
  const { resolvedTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  // جذر الكاشير هو حاوية بوابات Radix عشان الحوارات والقوائم تفضل جوه الجزيرة.
  const [rootEl, setRootEl] = useState(null);
  // Fill the shell column: without flex-1/min-h-0 here, LedgerPage's
  // h-full resolved against an auto-height root and every cashier page
  // ended mid-screen with a void below (live 2026-12-24, 7 pages).
  // No [&>*]:flex-1 — the Toaster is a sibling flex item and would
  // take half the height, halving every page (measured live).
  const className = ["cashier-root flex min-h-0 flex-1 flex-col [&>*]:min-h-0", fixed && "cashier-fixed", dark && "cashier-dark"]
    .filter(Boolean)
    .join(" ");
  // الهيكل (السايدبار والتنقل) جاي من DashboardLayout في النظام الرئيسي؛ هنا بس الثيم المعزول.
  return (
    <div ref={setRootEl} className={className} dir={dir}>
      <CashierPortalProvider container={rootEl}>
        <Suspense fallback={<PageSkeleton />}>
          <Outlet />
        </Suspense>
        {/* Every toast() in the cashier (sale done, stock warnings, errors) needs this host; the main app mounts a different toaster. */}
        <Toaster position="top-center" dir={dir} />
      </CashierPortalProvider>
    </div>
  );
}

// يُركَّب تحت /cashier/* في App.jsx (الدخول والصلاحيات من النظام الرئيسي).
export default function CashierApp() {
  return (
    <Routes>
      <Route element={<CashierLayout />}>
        <Route index element={<Navigate to="pos" replace />} />
        <Route path="activity-log" element={<Page0 />} />
        <Route path="exchanges" element={<Page1 />} />
        <Route path="exchanges/log" element={<Page2 />} />
        <Route path="expenses" element={<Page3 />} />
        <Route path="inventory" element={<Page4 />} />
        <Route path="inventory/movements" element={<Page5 />} />
        <Route path="inventory/stocktake" element={<Page6 />} />
        <Route path="inventory/import" element={<PageImport />} />
        <Route path="inventory/warehouses" element={<PageWarehouses />} />
        <Route path="inventory/transfers" element={<Navigate to="../inventory" replace />} />
        <Route path="inventory/replenishment" element={<PageReplenishment />} />
        <Route path="labels" element={<Page7 />} />
        <Route path="pos" element={<Page8 />} />
        <Route path="products/:productId/edit" element={<Page9 />} />
        <Route path="products" element={<Page10 />} />
        <Route path="products/new" element={<Page11 />} />
        <Route path="purchases" element={<Page12 />} />
        <Route path="reports" element={<Page13 />} />
        <Route path="returns" element={<Page14 />} />
        <Route path="returns/log" element={<Page15 />} />
        <Route path="sales/:invoiceId" element={<Page16 />} />
        <Route path="sales" element={<Page17 />} />
        {/* إعدادات الكاشير انتقلت لقسم الإعدادات الرئيسي (قسم إعدادات واحد). */}
        <Route path="settings" element={<Navigate to="/settings/pos" replace />} />
        <Route path="shifts" element={<Page19 />} />
        <Route path="supplier-returns" element={<Page20 />} />
        <Route path="suppliers" element={<Page21 />} />
        <Route path="*" element={<Navigate to="/cashier/pos" replace />} />
      </Route>
    </Routes>
  );
}
