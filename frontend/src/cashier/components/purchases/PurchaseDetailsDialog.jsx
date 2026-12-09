import { useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { toMinor } from "@/cashier/api/money";
import { PAYMENT_LABEL, RECEIPT_LABEL } from "@/cashier/api/purchasingAdapter";
import { colorHex } from "@/cashier/lib/uiConstants";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

// تفاصيل فاتورة توريد: البنود والتكاليف، حالة الاستلام وحالة الدفع منفصلتين، وإجراءاتها.
export default function PurchaseDetailsDialog({ open, onOpenChange, order, onPay, onReceive, onCancel, busy, error, canWrite = true }) {
  const [confirming, setConfirming] = useState(null); // "receive" | "cancel"
  const t = useOptionalT();
  const dir = useOptionalLang() === "ar" ? "rtl" : "ltr";
  if (!order) return null;
  const canPay = order.receipt === "received" && toMinor(order.balance) > 0;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-h-[92vh] max-w-2xl overflow-y-auto scroll-slim">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">فاتورة توريد {order.number}</DialogTitle>
          <DialogDescription className="flex flex-wrap items-center gap-[3px]">
            <span>{order.supplierName}</span>
            <span className="num">{fmtDateLong(order.date)}</span>
            <span className="font-semibold">{RECEIPT_LABEL[order.receipt]}</span>
            {order.receipt === "received" && <span className="font-semibold">• {PAYMENT_LABEL[order.payment]}</span>}
          </DialogDescription>
        </DialogHeader>

        <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
          <table className="w-full min-w-[560px] text-sm">
            <thead className="sticky top-0 bg-muted/70 backdrop-blur">
              <tr className="text-xs text-muted-foreground">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">الصنف</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">تكلفة الوحدة</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">الإجمالي</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {order.items.map((it, index) => (
                <tr key={`${it.variantId}-${index}`}>
                  <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                  <td className="h-[34px] px-2.5 py-0">
                    <span className="block font-medium">{it.name}</span>
                    {(it.color || it.size) && (
                      <span className="flex items-center gap-[3px] text-[11px] text-muted-foreground">
                        {it.color && <ColorSwatch color={it.color} hex={colorHex(it.color)} showLabel={false} />}
                        {it.size && <>مقاس {it.size}</>}
                      </span>
                    )}
                  </td>
                  <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(it.qty)}</td>
                  <td className="num h-[34px] px-2.5 py-0">{fmtMoney(it.unitCost)}</td>
                  <td className="num h-[34px] px-2.5 py-0 font-semibold">{fmtMoney(it.total)}</td>
                </tr>
              ))}
              <TableFillerRows rowCount={order.items.length} columns={4} />
            </tbody>
          </table>
        </div>

        <div className="grid gap-[3px] sm:grid-cols-3">
          <div className="rounded-lg bg-muted/50 px-3 py-2">
            <p className="text-[11px] text-muted-foreground">إجمالي الفاتورة</p>
            <p className="num font-heading text-base font-bold">{fmtMoney(order.total)}</p>
          </div>
          <div className="rounded-lg bg-emerald-50 px-3 py-2">
            <p className="text-[11px] text-emerald-800">المدفوع</p>
            <p className="num font-heading text-base font-bold text-emerald-700">{order.receipt === "received" ? fmtMoney(order.paid) : "—"}</p>
          </div>
          <div className="rounded-lg bg-amber-50 px-3 py-2">
            <p className="text-[11px] text-amber-800">المتبقي</p>
            <p className="num font-heading text-base font-bold text-amber-700">{order.receipt === "received" ? fmtMoney(order.balance) : "—"}</p>
          </div>
        </div>

        {order.note && <p className="rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">{order.note}</p>}
        {error && <p role="alert" className="rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]">{error}</p>}

        <div className="flex flex-wrap items-center justify-between gap-[3px]">
          <p className="num text-xs text-muted-foreground">{fmtInt(order.pieces)} قطعة</p>
          <div className="flex gap-[3px]">
            {order.receipt === "draft" && (
              <>
                <Button variant="outline" className="min-h-10" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.cancelInvoiceNeedsPermission", "إلغاء فاتورة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => setConfirming("cancel")}>إلغاء الفاتورة</Button>
                <Button className="min-h-10 font-bold" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.receiveNeedsPermission", "استلام البضاعة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => setConfirming("receive")}>استلام البضاعة</Button>
              </>
            )}
            {canPay && <Button className="min-h-10 font-bold" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.payNeedsPermission", "تسجيل دفعة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => onPay(order)}>تسجيل دفعة</Button>}
          </div>
        </div>
        {order.receipt === "received" && <p className="text-[11px] text-muted-foreground">لا يمكن إلغاء الفاتورة المستلمة: إن وُجدت بضاعة ستُعاد إلى المورد، فسجّل مرتجع مورد.</p>}
        {!canWrite && <p className="text-[11px] font-semibold text-muted-foreground">{t("pur.readOnlyNote", "الاستلام والإلغاء والدفع يتطلبون صلاحية «inventory:write» من صاحب المحل — العرض فقط.")}</p>}
      </DialogContent>
      <ConfirmDialog
        open={!!confirming}
        onOpenChange={(next) => !next && setConfirming(null)}
        title={confirming === "receive" ? t("pur.confirmReceiveTitle", { number: order.number, _fallback: "استلام بضاعة الفاتورة {number}؟" }) : t("pur.confirmCancelTitle", { number: order.number, _fallback: "إلغاء الفاتورة {number}؟" })}
        description={
          confirming === "receive"
            ? t("pur.confirmReceiveBody", "البضاعة هتدخل المخزن وتدخل تكلفتها في متوسط تكلفة الأصناف. الاستلام لا يمكن التراجع عنه — أي إرجاع بعد كده بيكون بمرتجع مورد.")
            : t("pur.confirmCancelBody", "الفاتورة المسودة هتتلغي ومش هتدخل أي بضاعة أو تكلفة. الإلغاء لا يمكن التراجع عنه.")
        }
        confirmLabel={confirming === "receive" ? "استلام البضاعة" : "إلغاء الفاتورة"}
        tone={confirming === "receive" ? "primary" : "danger"}
        onConfirm={() => {
          const action = confirming;
          setConfirming(null);
          if (action === "receive") onReceive(order);
          else onCancel(order);
        }}
      />
    </Dialog>
  );
}
