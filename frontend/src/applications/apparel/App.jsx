import { lazy, Suspense } from "react";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import ApparelShell from "./components/ApparelShell";
import { Toaster } from "@/applications/apparel/components/ui/sonner";
import PageSkeleton from "@/applications/apparel/components/ui-kit/PageSkeleton";
import "./cashier.css";
import { appPath } from "./basePath";

// كل صفحات الكاشير تُحمَّل عند الطلب حتى لا تثقل باقي النظام.
const Page0 = lazy(() => import("./routes/_authed/activity-log.jsx"));
const Page1 = lazy(() => import("./routes/_authed/exchanges.index.jsx"));
const Page2 = lazy(() => import("./routes/_authed/exchanges.log.jsx"));
const Page3 = lazy(() => import("./routes/_authed/expenses.jsx"));
const Page4 = lazy(() => import("./routes/_authed/inventory.index.jsx"));
const Page5 = lazy(() => import("./routes/_authed/inventory.movements.jsx"));
const Page6 = lazy(() => import("./routes/_authed/inventory.stocktake.jsx"));
const PageImport = lazy(() => import("./routes/_authed/inventory.import.jsx"));
const PageLocations = lazy(() => import("./routes/_authed/inventory.locations.jsx"));
const PageTransfers = lazy(() => import("./routes/_authed/inventory.transfers.jsx"));
const PageReceiving = lazy(() => import("./routes/_authed/purchases.receiving.jsx"));
const PageSupplierPayments = lazy(() => import("./routes/_authed/suppliers.payments.jsx"));
const PageCustomerFile = lazy(() => import("./routes/_authed/customers.$customerId.jsx"));
const PageMarketing = lazy(() => import("./routes/_authed/marketing.jsx"));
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
const PageDashboard = lazy(() => import("@/pages/Home"));
const PageCustomers = lazy(() => import("@/pages/Customers"));
const PageSettings = lazy(() => import("./routes/_authed/settings.jsx"));

// شاشات العمل (بيع / مرتجع / استبدال): ارتفاعها ارتفاع الشاشة والصفحة لا تتمرّر، الجداول فقط تتمرّر داخليًا.
// نفس القاعدة على المسار القانوني /apparel وعلى مسار التوافق /cashier.
const WORK_SURFACE = /^\/(apparel|cashier)\/(pos|returns|exchanges)\/?$/;

function CashierLayout() {
  const { pathname } = useLocation();
  const fixed = WORK_SURFACE.test(pathname);
  // التطبيق بغلافه هو: سايدبار من إجابة السيرفر، وهيدر خاص بالمحل، مش غلاف داشبورد المنصة.
  return (
    <ApparelShell>
      <div className={fixed ? "cashier-root cashier-fixed" : "cashier-root"} dir="rtl">
        <Suspense fallback={<PageSkeleton />}>
          <Outlet />
        </Suspense>
        {/* Every toast() in the cashier (sale done, stock warnings, errors) needs this host; the main app mounts a different toaster. */}
        <Toaster position="top-center" dir="rtl" />
      </div>
    </ApparelShell>
  );
}

// يُركَّب تحت /cashier/* في App.jsx (الدخول والصلاحيات من النظام الرئيسي).
export default function CashierApp() {
  return (
    <Routes>
      <Route element={<CashierLayout />}>
        <Route index element={<Navigate to="dashboard" replace />} />
        <Route path="dashboard" element={<PageDashboard />} />
        <Route path="customers" element={<PageCustomers />} />
        <Route path="activity-log" element={<Page0 />} />
        <Route path="exchanges" element={<Page1 />} />
        <Route path="exchanges/log" element={<Page2 />} />
        <Route path="expenses" element={<Page3 />} />
        <Route path="inventory" element={<Page4 />} />
        <Route path="inventory/movements" element={<Page5 />} />
        <Route path="inventory/stocktake" element={<Page6 />} />
        <Route path="inventory/import" element={<PageImport />} />
        <Route path="inventory/locations" element={<PageLocations />} />
        <Route path="inventory/transfers" element={<PageTransfers />} />
        <Route path="purchases/receiving" element={<PageReceiving />} />
        <Route path="suppliers/payments" element={<PageSupplierPayments />} />
        <Route path="customers/:customerId" element={<PageCustomerFile />} />
        <Route path="marketing" element={<PageMarketing />} />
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
        {/* إعدادات المحل بتفتح جوه التطبيق: كل قسم من إجابة السيرفر، مش تحويل لقسم الكاشير. */}
        <Route path="settings" element={<PageSettings />} />
        <Route path="shifts" element={<Page19 />} />
        {/* A module per URL: the old single-page tab strip is now a set of real pages. */}
        <Route path="supplier-returns" element={<Page20 />} />
        <Route path="suppliers" element={<Page21 />} />
        <Route path="*" element={<Navigate to={appPath("/dashboard")} replace />} />
      </Route>
    </Routes>
  );
}
