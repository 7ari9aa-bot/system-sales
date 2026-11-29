import BusinessPulse from "@/components/dashboard/sections/BusinessPulse";
import ModuleLaunchpad from "@/components/dashboard/sections/ModuleLaunchpad";
import NeedsAttention from "@/components/dashboard/sections/NeedsAttention";
import SalesPerformance from "@/components/dashboard/sections/SalesPerformance";
import { InventorySnapshot } from "@/components/dashboard/sections/Snapshots";
import { shellHasModule, useAppShell } from "@/lib/appShell";

/** الداشبورد — صفحة ملخّص نظيفة. كل وظيفة بصفحتها الخاصة:
 *  الذكاء على /ai، المخزون على /cashier/inventory، التحليلات على /analytics.
 *  هنا بس: نبض الأعمال، ما يحتاج انتباه، أداء المبيعات، ولمحة المخزون.
 *
 *  وأي بلوك بيخص وحدة مش موجودة في التطبيق المختار ما بيترسمش: محل مش شاري مخزون
 *  مش هيلاقي لمحة مخزون فاضية. `null` (السيرفر لسه ما ردش) معناها «ما تعرفش»، مش
 *  «ممنوع»، فالصفحة بتفضل كاملة لحد ما الإجابة توصل. */
export default function Home() {
  const { shell } = useAppShell();
  const hasSales = shellHasModule(shell, "sales");
  const hasInventory = shellHasModule(shell, "inventory");
  const both = hasSales !== false && hasInventory !== false;

  return (
    <div className="space-y-4 animate-fade-in xl:space-y-5">
      {hasSales !== false && <BusinessPulse />}

      <ModuleLaunchpad />

      <NeedsAttention />

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        {hasSales !== false && (
          <div className={both ? "xl:col-span-2 min-h-0" : "xl:col-span-3 min-h-0"}>
            <SalesPerformance />
          </div>
        )}
        {hasInventory !== false && (
          <div className={both ? "xl:col-span-1 min-h-0" : "xl:col-span-3 min-h-0"}>
            <InventorySnapshot />
          </div>
        )}
      </div>
    </div>
  );
}
