import { useEffect, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { toMinor } from "@/cashier/api/money";
import { PAYMENT_LABEL, RECEIPT_LABEL, buildGoodsReceipt } from "@/cashier/api/purchasingAdapter";
import { colorHex } from "@/cashier/lib/uiConstants";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

// One error-alert style for both alerts in this dialog (design-guard
// literal ratchet: the same colours, written once).
const ERROR_ALERT =
  "rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]";

// تفاصيل فاتورة توريد: البنود والتكاليف، حالة الاستلام وحالة الدفع منفصلتين، وإجراءاتها.
// طلب مفتوح (مسودة/طلب من مورد/استلام جزئي) يقدر يستلم جزئيًا: سليم يدخل المخزن،
// تالف يقفل من الطلب من غير ما يدخل مخزن ولا مستحق، والباقي يفضل مفتوح.
export default function PurchaseDetailsDialog({
  open,
  onOpenChange,
  order,
  onPay,
  onReceive,
  onCancel,
  busy,
  error,
  canWrite = true,
  receipts = [],
  onPartialDraft,
  onPartialConfirm,
  onPostReceipt,
  onCancelReceipt,
  partialBusy = false,
  partialError = null,
}) {
  const [confirming, setConfirming] = useState(null); // "receive" | "cancel"
  const [entries, setEntries] = useState({}); // lineId -> { good, damaged }
  const [localError, setLocalError] = useState("");
  const t = useOptionalT();
  const dir = useOptionalLang() === "ar" ? "rtl" : "ltr";

  useEffect(() => {
    if (open) {
      setEntries({});
      setLocalError("");
    }
  }, [open, order?.id]);

  if (!order) return null;
  const arrived = order.receipt === "received" || order.receipt === "partially_received";
  const canPay = arrived && order.supplierId && toMinor(order.balance) > 0;
  const openOrder = ["draft", "approved", "sent", "partially_received"].includes(order.receipt);
  const remainingItems = order.items.filter((it) => (it.remaining ?? 0) > 0);
  const draftReceipts = (receipts ?? []).filter((r) => r.status === "draft");

  function partialPayload() {
    const built = buildGoodsReceipt(
      remainingItems.map((it) => ({
        lineId: it.lineId,
        variantId: it.variantId,
        remaining: it.remaining,
        good: entries[it.lineId]?.good ?? "",
        damaged: entries[it.lineId]?.damaged ?? "",
        unitCost: it.unitCost,
      })),
    );
    if (!built.ok) {
      setLocalError(built.error);
      return null;
    }
    setLocalError("");
    return built.payload;
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="max-h-[92vh] w-[calc(100vw-1rem)] max-w-2xl overflow-y-auto scroll-slim [&>*]:min-w-0">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">فاتورة توريد {order.number}</DialogTitle>
          <DialogDescription className="flex flex-wrap items-center gap-3">
            <span>{order.supplierName}</span>
            <span className="num">{fmtDateLong(order.date)}</span>
            <span className="font-semibold">{RECEIPT_LABEL[order.receipt] ?? order.receipt}</span>
            {arrived && order.supplierId && <span className="font-semibold">• {PAYMENT_LABEL[order.payment]}</span>}
          </DialogDescription>
        </DialogHeader>

        <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
          <table className="w-full min-w-[560px] text-sm">
            <thead className="sticky top-0 bg-muted/70 backdrop-blur">
              <tr className="text-xs text-muted-foreground">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">الصنف</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">وصل</th>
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
                      <span className="flex items-center gap-3 text-[11px] text-muted-foreground">
                        {it.color && <ColorSwatch color={it.color} hex={colorHex(it.color)} showLabel={false} />}
                        {it.size && <>مقاس {it.size}</>}
                      </span>
                    )}
                  </td>
                  <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(it.qty)}</td>
                  <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(it.quantityReceived ?? 0)}</td>
                  <td className="num h-[34px] px-2.5 py-0">{fmtMoney(it.unitCost)}</td>
                  <td className="num h-[34px] px-2.5 py-0 font-semibold">{fmtMoney(it.total)}</td>
                </tr>
              ))}
              <TableFillerRows rowCount={order.items.length} columns={5} />
            </tbody>
          </table>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div className="rounded-lg bg-muted/50 px-3 py-2">
            <p className="text-[11px] text-muted-foreground">إجمالي الفاتورة</p>
            <p className="num font-heading text-base font-bold">{fmtMoney(order.total)}</p>
          </div>
          <div className="rounded-lg bg-emerald-50 px-3 py-2">
            <p className="text-[11px] text-emerald-800">المدفوع</p>
            <p className="num font-heading text-base font-bold text-emerald-700">{arrived && order.supplierId ? fmtMoney(order.paid) : "—"}</p>
          </div>
          <div className="rounded-lg bg-amber-50 px-3 py-2">
            <p className="text-[11px] text-amber-800">المتبقي</p>
            <p className="num font-heading text-base font-bold text-amber-700">{arrived && order.supplierId ? fmtMoney(order.balance) : "—"}</p>
          </div>
        </div>

        {order.note && <p className="rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">{order.note}</p>}
        {!order.supplierId && arrived && (
          <p className="rounded-lg bg-muted/50 px-3 py-2 text-xs text-muted-foreground">البضاعة دي وصلت من غير مورد مسجل: الكمية والتكلفة متسجلين، ومفيش مستحق لحد.</p>
        )}

        {openOrder && remainingItems.length > 0 && onPartialConfirm && (
          <div className="rounded-xl border border-border p-3">
            <p className="mb-1 text-xs font-bold text-muted-foreground">استلام جزئي — اللي وصل فعلًا</p>
            <p className="mb-2 text-[11px] text-muted-foreground">السليم يدخل المخزن ومتوسط التكلفة. التالف يقفل من الطلب من غير ما يدخل مخزن ولا مستحق. اللي ما تكتبوش يفضل مفتوح للشحنة الجاية.</p>
            <div className="overflow-x-auto scroll-slim">
              <table className="w-full min-w-[520px] text-sm">
                <thead>
                  <tr className="text-xs text-muted-foreground">
                    <th className="px-2.5 py-1.5 text-start font-semibold">الصنف</th>
                    <th className="px-2.5 py-1.5 text-center font-semibold">المتبقي</th>
                    <th className="px-2.5 py-1.5 text-center font-semibold">وصل سليم</th>
                    <th className="px-2.5 py-1.5 text-center font-semibold">وصل تالف</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {remainingItems.map((it) => (
                    <tr key={it.lineId ?? it.variantId}>
                      <td className="px-2.5 py-1.5 font-medium">
                        {[it.name, it.color, it.size ? `مقاس ${it.size}` : ""].filter(Boolean).join(" · ")}
                      </td>
                      <td className="num px-2.5 py-1.5 text-center">{fmtInt(it.remaining)}</td>
                      <td className="px-1.5 py-1.5 text-center">
                        <Input
                          inputMode="numeric"
                          className="num mx-auto h-9 w-20 text-center"
                          value={entries[it.lineId]?.good ?? ""}
                          onChange={(e) => setEntries((prev) => ({ ...prev, [it.lineId]: { ...prev[it.lineId], good: e.target.value } }))}
                          placeholder="0"
                          aria-label={`وصل سليم ${it.name}`}
                        />
                      </td>
                      <td className="px-1.5 py-1.5 text-center">
                        <Input
                          inputMode="numeric"
                          className="num mx-auto h-9 w-20 text-center"
                          value={entries[it.lineId]?.damaged ?? ""}
                          onChange={(e) => setEntries((prev) => ({ ...prev, [it.lineId]: { ...prev[it.lineId], damaged: e.target.value } }))}
                          placeholder="0"
                          aria-label={`وصل تالف ${it.name}`}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(localError || partialError) && (
              <p role="alert" className={`mt-2 ${ERROR_ALERT}`}>{localError || partialError}</p>
            )}
            <div className="mt-3 flex flex-wrap gap-3">
              <Button
                variant="outline"
                className="min-h-10 font-bold"
                disabled={partialBusy || !canWrite}
                onClick={() => {
                  const payload = partialPayload();
                  if (payload) onPartialDraft?.(order, payload);
                }}
              >
                حفظ كمسودة استلام
              </Button>
              <Button
                className="min-h-10 font-bold"
                disabled={partialBusy || !canWrite}
                onClick={() => {
                  const payload = partialPayload();
                  if (payload) onPartialConfirm(order, payload);
                }}
              >
                {partialBusy ? "جارٍ الاستلام..." : "تأكيد الاستلام"}
              </Button>
            </div>
          </div>
        )}

        {draftReceipts.length > 0 && (
          <div className="rounded-xl border border-border p-3">
            <p className="mb-2 text-xs font-bold text-muted-foreground">مسودات استلام لسه ما اتأكدتش</p>
            <ul className="space-y-2">
              {draftReceipts.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 text-sm">
                  <span className="num">
                    {r.number} • {fmtInt((r.lines ?? []).reduce((s, l) => s + l.quantity, 0))} قطعة
                  </span>
                  <span className="flex gap-3">
                    <Button variant="outline" className="min-h-9" disabled={partialBusy || !canWrite} onClick={() => onCancelReceipt?.(r)}>
                      إلغاء المسودة
                    </Button>
                    <Button className="min-h-9 font-bold" disabled={partialBusy || !canWrite} onClick={() => onPostReceipt?.(r)}>
                      تأكيد الاستلام
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {error && <p role="alert" className={ERROR_ALERT}>{error}</p>}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="num text-xs text-muted-foreground">{fmtInt(order.pieces)} قطعة</p>
          <div className="flex gap-3">
            {openOrder && order.receipt !== "partially_received" && (
              <>
                <Button variant="outline" className="min-h-10" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.cancelInvoiceNeedsPermission", "إلغاء فاتورة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => setConfirming("cancel")}>إلغاء الفاتورة</Button>
                <Button className="min-h-10 font-bold" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.receiveNeedsPermission", "استلام البضاعة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => setConfirming("receive")}>استلام الكل</Button>
              </>
            )}
            {order.receipt === "partially_received" && remainingItems.length > 0 && (
              <Button className="min-h-10 font-bold" disabled={busy || !canWrite} onClick={() => setConfirming("receive")}>استلام الباقي كله</Button>
            )}
            {canPay && <Button className="min-h-10 font-bold" disabled={busy || !canWrite} title={canWrite ? undefined : t("pur.payNeedsPermission", "تسجيل دفعة يتطلب صلاحية «inventory:write» من صاحب المحل.")} onClick={() => onPay(order)}>تسجيل دفعة</Button>}
          </div>
        </div>
        {order.receipt === "received" && order.supplierId && <p className="text-[11px] text-muted-foreground">لا يمكن إلغاء الفاتورة المستلمة: إن وُجدت بضاعة ستُعاد إلى المورد، فسجّل مرتجع مورد.</p>}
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
