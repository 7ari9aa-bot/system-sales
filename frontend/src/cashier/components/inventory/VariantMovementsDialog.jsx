import { History } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { colorHex } from "@/cashier/lib/uiConstants";
import { useVariantMovements } from "@/cashier/api/useMovements";
import { fmtDateTime, fmtInt } from "@/cashier/lib/format";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const DOC_LABEL = { order: "فاتورة", purchase_order: "فاتورة شراء", supplier_return: "مرتجع مورد" };

// What the movement hangs off. A manual adjustment names no document, so say so instead of a dash.
function docLabel(m) {
  if (m.docType) return DOC_LABEL[m.docType] ?? m.docType;
  return m.reason === "adjustment" ? "تسوية يدوية" : null;
}

// حركات متغير واحد (لون / مقاس) مع الرصيد بعد كل حركة.
export default function VariantMovementsDialog({ open, onOpenChange, variant, warehouseId = "", warehouseName = "" }) {
  const ledger = useVariantMovements(open ? variant?.id : null, warehouseId);
  if (!variant) return null;
  // Reservation hold/release rows are availability bookkeeping, not goods moving: keep them out of
  // the in/out table so the running balance reads cleanly.
  const rows = (ledger.data ?? []).filter((m) => !m.availabilityOnly);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-h-[92vh] max-w-2xl overflow-y-auto scroll-slim">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{variant.productName}</DialogTitle>
          <DialogDescription className="flex flex-wrap items-center gap-[3px]">
            <ColorSwatch color={variant.color} hex={colorHex(variant.color)} />
            <span>مقاس {variant.size}</span>
            <span className="num">{variant.sku}</span>
            <span className="num">
              الرصيد المتوفر: {fmtInt(variant.available ?? variant.stock)} قطعة
              {Number(variant.reserved) > 0 ? ` (${fmtInt(variant.reserved)} محجوز من ${fmtInt(variant.stock)})` : ""}
            </span>
            {warehouseId ? (
              <span className="text-xs text-muted-foreground">
                حركات {warehouseName || "الفرع"} فقط
              </span>
            ) : null}
          </DialogDescription>
        </DialogHeader>

        {ledger.isError ? (
          <div role="alert" className="p-6 text-center text-sm">
            <p className="font-medium text-rose-700">تعذّر تحميل سجل الحركات</p>
            <button type="button" className="mt-2 text-xs underline text-muted-foreground hover:text-foreground" onClick={() => ledger.refetch()}>
              إعادة المحاولة
            </button>
          </div>
        ) : (
          <>
          {ledger.isPending ? (
            <p role="status" className="text-sm text-muted-foreground">جارٍ تحميل سجل الحركات…</p>
          ) : rows.length === 0 ? (
            <EmptyState icon={History} title="لا توجد حركات مسجلة" description="لم تُسجَّل أي حركة على هذا الصنف أو المقاس حتى الآن." compact />
          ) : null}
          <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
            <table className="w-full min-w-[520px] text-sm">
              <thead className="sticky top-0 bg-muted/70 backdrop-blur">
                <tr className="text-xs text-muted-foreground">
                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">التاريخ والوقت</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">نوع الحركة</th>
                  <th className="h-8 px-2.5 py-0 text-center font-semibold">وارد (+)</th>
                  <th className="h-8 px-2.5 py-0 text-center font-semibold">صادر (-)</th>
                  <th className="h-8 px-2.5 py-0 text-center font-semibold">الرصيد بعد الحركة</th>
                  <th className="h-8 px-2.5 py-0 text-start font-semibold">المستند / الفاتورة</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((m, index) => (
                  <tr key={m.id}>
                    <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                    <td className="num h-[34px] px-2.5 py-0 text-xs text-muted-foreground">{fmtDateTime(m.date)}</td>
                    <td className="h-[34px] px-2.5 py-0">
                      <StatusBadge kind="movement" value={m.reason} />
                    </td>
                    <td className="num h-[34px] px-2.5 py-0 text-center text-emerald-600">{m.qtyIn || "—"}</td>
                    <td className="num h-[34px] px-2.5 py-0 text-center text-rose-600">{m.qtyOut || "—"}</td>
                    <td className="num h-[34px] px-2.5 py-0 text-center font-bold">{m.balance}</td>
                    <td className="num h-[34px] px-2.5 py-0 text-xs">
                      {m.isCount ? `جرد: العدّ ${m.counted}` : (docLabel(m) ?? "—")}
                      {m.isCount && m.delta === null ? " (الفرق غير معروف)" : ""}
                    </td>
                  </tr>
                ))}
                <TableFillerRows rowCount={rows.length} columns={6} />
              </tbody>
            </table>
          </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}