import { useMemo, useState } from "react";
import { History, Save } from "lucide-react";
import { toast } from "sonner";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@/cashier/components/ui/button";
import { catalogApi } from "@/cashier/api/catalogApi";
import { defaultWarehouseId } from "@/cashier/api/useCatalogWrite";
import { CATALOG_KEY } from "@/cashier/api/usePosSale";
import { STOCK_KEY } from "@/cashier/api/useStock";
import { fmtMoneyShort } from "@/cashier/lib/format";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { draftFromVariants, planQuickEdit } from "./quickEdit";

const INPUT =
  "num h-9 w-full rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-2 text-[13px] outline-none focus:border-primary focus:ring-2 focus:ring-primary/20";

/**
 * تعديل سعر ورصيد المقاسات من نفس شاشة المخزون.
 *
 * الرصيد في الخادم حركة مش عمود، فكل تغيير رصيد بيتحول لحركة مخزون بسبب «adjustment»، والسعر
 * بيتحول لـPATCH على التركيبة. نفس المسارات اللي الديسكتوب بيستخدمها، فالسلوك واحد على أي شاشة.
 */
export default function QuickEditPanel({ product, onMovements, access: injectedAccess }) {
  const queryClient = useQueryClient();
  const variants = product?.variants ?? [];
  const [draft, setDraft] = useState(() => draftFromVariants(variants));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // الرصيد والسعر بيتكتبوا بصلاحية inventory:write. الموظف اللي مش معاه الصلاحية بيشوف الأرقام
  // ويقراها، والأزرار بتتعطّل قبل ما ياخد 403 من السيرفر (السيرفر يفضل هو الحكم).
  // `access` اختياري للاختبار: الشاشة بتقرا من usePermissions، والاختبار بيدّيها الإجابة جاهزة
  // عشان يقدر يشوف بعينه إن الحقول بتتعطّل من غير ما يحتاج متصفح.
  const liveAccess = usePermissions();
  const access = injectedAccess ?? liveAccess;
  const canWrite = mayWrite(access, INVENTORY_WRITE);

  // المسودة بتتفتح من أرقام المنتج الحالية كل مرة يفتح فيها منتج تاني.
  const seed = useMemo(() => draftFromVariants(variants), [variants]);
  const plan = planQuickEdit(variants, draft);

  function set(id, field, value) {
    setDraft((d) => ({ ...d, [id]: { ...(d[id] ?? {}), [field]: value } }));
  }

  function reset() {
    setDraft(seed);
    setError("");
  }

  async function save() {
    if (plan.errors.length) {
      setError(plan.errors[0].message);
      return;
    }
    if (plan.empty) {
      toast.info("لا يوجد تغيير في السعر أو الرصيد.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      for (const change of plan.priceChanges) {
        await catalogApi.setVariantPrice(change.variantId, change.price);
      }
      if (plan.stockMoves.length) {
        const warehouseId = await defaultWarehouseId();
        for (const move of plan.stockMoves) {
          await catalogApi.moveStock({
            variantId: move.variantId,
            warehouseId,
            direction: move.direction,
            quantity: move.quantity,
            reason: "adjustment",
          });
        }
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: CATALOG_KEY }),
        queryClient.invalidateQueries({ queryKey: STOCK_KEY }),
      ]);
      const parts = [];
      if (plan.priceChanges.length) parts.push(`${plan.priceChanges.length} سعر`);
      if (plan.stockMoves.length) parts.push(`${plan.stockMoves.length} رصيد`);
      toast.success(`تم الحفظ: ${parts.join(" و ")}.`);
    } catch (e) {
      setError(e?.message || "تعذّر حفظ التعديل، يُرجى المحاولة مرة أخرى.");
    } finally {
      setBusy(false);
    }
  }

  if (!variants.length) return null;

  return (
    <section className="rounded-2xl border p-3 border-border bg-[#FBF9F5]" data-testid="quick-edit">
      <div className="mb-2 flex items-center justify-between gap-3">
        <h3 className="m-0 text-[13px] font-semibold text-foreground">تعديل سعر أو رصيد مقاس</h3>
        <span className="text-[11px] text-muted-foreground">التعديل نفسه على سطح المكتب</span>
      </div>

      <div className="flex flex-col gap-3">
        {variants.map((v) => {
          const label = [v.color, v.size].filter(Boolean).join(" / ") || v.sku || "مقاس";
          const row = draft[v.id] ?? {};
          return (
            <div
              key={v.id}
              className="flex flex-wrap items-end gap-3 rounded-xl border p-2.5 border-border bg-card"
              data-testid={`quick-edit-${v.id}`}
            >
              <span className="min-w-0 flex-1 basis-full text-[12.5px] font-semibold text-foreground sm:basis-auto">
                {label}
              </span>
              <label className="flex w-[calc(50%-4px)] flex-col gap-1 text-[10.5px] text-muted-foreground sm:w-24">
                السعر
                <input
                  className={INPUT}
                  inputMode="decimal"
                  value={row.price ?? ""}
                  aria-label={`سعر ${label}`}
                  disabled={!canWrite}
                  onChange={(e) => set(v.id, "price", e.target.value)}
                />
              </label>
              <label className="flex w-[calc(50%-4px)] flex-col gap-1 text-[10.5px] text-muted-foreground sm:w-20">
                الرصيد
                <input
                  className={INPUT}
                  inputMode="numeric"
                  value={row.stock ?? ""}
                  aria-label={`رصيد ${label}`}
                  disabled={!canWrite}
                  onChange={(e) => set(v.id, "stock", e.target.value)}
                />
              </label>
              <span className="num hidden text-[11px] text-muted-foreground sm:block">حاليًا {fmtMoneyShort(v.sellPrice ?? v.price)}</span>
              {onMovements && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-9 gap-3 text-xs"
                  onClick={() => onMovements(v)}
                >
                  <History className="h-3.5 w-3.5" />
                  الحركات
                </Button>
              )}
            </div>
          );
        })}
      </div>

      {!canWrite && (
        <p className="m-0 mt-2 text-[12px] font-semibold text-muted-foreground" data-testid="quick-edit-readonly">
          الأرقام للعرض فقط: تعديل السعر أو الرصيد يتطلب صلاحية «inventory:write» من صاحب المحل.
        </p>
      )}

      {error && (
        <p role="alert" className="m-0 mt-2 text-[12px] font-semibold text-[#C6432F]">
          {error}
        </p>
      )}

      <div className="mt-2 flex flex-wrap gap-3">
        <Button
          type="button"
          className="h-auto gap-3 rounded-[10px] border !bg-[#A94C08] px-4 py-2.5 text-[13px] font-semibold !text-white hover:!bg-[#8F4006] border-primary"
          disabled={busy || !canWrite}
          onClick={save}
        >
          <Save className="h-4 w-4" />
          {busy ? "جارٍ الحفظ…" : "حفظ التعديلات"}
        </Button>
        <Button type="button" variant="ghost" className="h-auto px-3 py-2.5 text-[13px]" disabled={busy} onClick={reset}>
          إلغاء التغييرات
        </Button>
      </div>
    </section>
  );
}
