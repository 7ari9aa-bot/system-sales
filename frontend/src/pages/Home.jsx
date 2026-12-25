import React, { Suspense, lazy } from "react";
import ApparelDashboard from "@/apparel/dashboard/ApparelDashboard";
import { useActiveSector } from "@/hooks/useActiveSector";
import { useAuth } from "@/lib/AuthContext";
import { Skeleton } from "@/components/dashboard/ui";

// The generic (non-apparel) dashboard is a lazy chunk: apparel shops —
// the built vertical — never download its sections or fire its reads.
const GenericDashboard = lazy(() => import("./GenericDashboard"));

/**
 * الداشبورد الرئيسية — تتكيف وتتحول بالكامل إلى لوحة تحكم التطبيق المفعّل للمتجر.
 * التطبيق المعتمد حالياً هو تطبيق الملابس: فتكون الداشبورد بالكامل مخصصة لقطاع الملابس ومكوناتها التخصصية.
 */
export default function Home() {
  const { user, isLoadingAuth } = useAuth();
  const { sector } = useActiveSector();

  // The active app's vertical decides the dashboard (useActiveSector reads
  // the app entity, never tenants[0]). Apparel is the one vertical
  // dashboard built so far; "general" is the pre-vertical default, which
  // the apparel pack serves. Every other vertical lands on the generic
  // fallback until its own dashboard is built — never on apparel.
  // While the session loads the sector is unknown: skeleton, never a flash
  // of the apparel dashboard for a non-apparel account (A38).
  if (isLoadingAuth || !user) {
    return (
      <div className="space-y-4" role="status" aria-busy="true" aria-label="جارٍ تحميل لوحة التحكم">
        <Skeleton className="h-7 w-56" />
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
          {[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-28" />)}
        </div>
        <Skeleton className="h-64" />
      </div>
    );
  }

  if (sector === "apparel" || sector === "general") {
    return <ApparelDashboard />;
  }

  // Fallback لأي قطاع مستقبلي
  return (
    <Suspense fallback={null}>
      <GenericDashboard />
    </Suspense>
  );
}
