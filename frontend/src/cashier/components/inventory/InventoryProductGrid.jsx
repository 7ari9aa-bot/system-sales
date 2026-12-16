import { useState } from "react";
import { Inbox } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import ProductCard from "@/cashier/components/inventory/ProductCard";
import { arabicCount } from "@/cashier/lib/format";
import { groupVariantsByProduct } from "@/cashier/lib/inventoryGroups";

// شبكة بطاقات المنتجات المعروضة حسب فلاتر المخزون الحالية.
const PAGE = 60;

export default function InventoryProductGrid({ rows, onOpen, onShowLow, matchedOnly = false }) {
  const products = groupVariantsByProduct(rows, { matchedOnly });
  // Rendering every card of a big catalogue janks low-end phones (D-15):
  // show a page at a time, with the rest one tap away.
  const [shown, setShown] = useState(PAGE);
  const visible = products.slice(0, shown);

  return (
    <section className="animate-inv-rise flex flex-col gap-3 [animation-delay:.3s]">
      <div>
        <h2 className="text-[15px] font-semibold">المنتجات ضمن جدول المخزون</h2>
        <p className="mt-1 text-[11px] text-muted-foreground">
          {arabicCount(products.length, { zero: "لا منتجات", one: "منتج واحد", two: "منتجان", few: "منتجات", many: "منتجًا" })} • {arabicCount(rows.length, { zero: "لا متغيرات", one: "متغير واحد", two: "متغيران", few: "متغيرات", many: "متغيرًا" })} حسب التصفيات الحالية
        </p>
      </div>

      {products.length === 0 ? (
        <div className="rounded-2xl border border-border bg-card">
          <EmptyState
            icon={Inbox}
            title="لا توجد أصناف مطابقة"
            description="حاول تغيير التصنيف أو الفرع أو حالة الرصيد."
            action={
              <Button variant="outline" size="sm" onClick={onShowLow}>
                اعرض النواقص
              </Button>
            }
          />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:gap-3 lg:grid-cols-3 xl:grid-cols-4">
            {visible.map((p) => (
              <ProductCard key={p.id} product={p} onOpen={(product) => onOpen(product.id)} />
            ))}
          </div>
          {products.length > visible.length && (
            <Button variant="outline" className="min-h-10 self-center" onClick={() => setShown((n) => n + PAGE)}>
              عرض المزيد ({arabicCount(products.length - visible.length, { zero: "لا منتجات متبقية", one: "منتج واحد متبقٍ", two: "منتجان متبقيان", few: "منتجات متبقية", many: "منتجًا متبقيًا" })})
            </Button>
          )}
        </>
      )}
    </section>
  );
}