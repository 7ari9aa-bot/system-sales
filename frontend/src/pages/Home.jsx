import BusinessPulse from "@/components/dashboard/sections/BusinessPulse";
import NeedsAttention from "@/components/dashboard/sections/NeedsAttention";
import SalesPerformance from "@/components/dashboard/sections/SalesPerformance";
import { InventorySnapshot } from "@/components/dashboard/sections/Snapshots";
import ApparelLaunchpad from "@/components/dashboard/sections/ApparelLaunchpad";
import { useActiveSector } from "@/hooks/useActiveSector";

/** الداشبورد — صفحة ملخّص نظيفة تتكيف تلقائياً مع التطبيق/القطاع المفعّل للمتجر.
 *  لو المتجر قطاع ملابس: تظهر لوحة تشغيل الملابس ومصفوفات المقاسات ونقاط البيع الخاصة بها.
 *  الذكاء على /ai، المخزون على /cashier/inventory، التحليلات على /analytics.
 */
export default function Home() {
  const { isApparel } = useActiveSector();

  return (
    <div className="space-y-4 animate-fade-in xl:space-y-5">
      {isApparel && <ApparelLaunchpad />}

      <BusinessPulse />

      <NeedsAttention />

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2 min-h-0">
          <SalesPerformance />
        </div>
        <div className="xl:col-span-1 min-h-0">
          <InventorySnapshot />
        </div>
      </div>
    </div>
  );
}
