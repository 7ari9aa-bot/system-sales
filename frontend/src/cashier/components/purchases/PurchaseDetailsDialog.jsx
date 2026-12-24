import { useEffect, useState } from "react";
import { Barcode, Pencil, Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { toMinor } from "@/cashier/api/money";
import { buildGoodsReceipt, daysBetweenIso } from "@/cashier/api/purchasingAdapter";
import { colorHex } from "@/cashier/lib/uiConstants";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";
import { useOptionalT } from "@/lib/i18n";
import { CARD_SOFT, ERROR_ALERT, MoneyBlock, PAYMENT_TONE, Pill, RECEIPT_TONE, STRIP, methodLabel, useDir, useStateLabels } from "./purchaseUi";

const ARRIVED = ["received", "partially_received", "closed_short"];
const OPEN = ["draft", "approved", "sent", "partially_received"];

/**
 * Invoice profile (deep-linked ?invoice=<id>): lines are the big surface
 * with partial-receipt good/damaged columns merged into the same table;
 * money + actions sit in a fixed side column (remaining is the big
 * number); payments and receipt documents are tabs under the lines.
 * Supplier name cross-links to the supplier profile.
 */
export default function PurchaseDetailsDialog({
  open, onOpenChange, order, onPay, onReceive, onCancel, busy, error,
  canWrite = true, canPay = true, receipts = [], receiptsState = {},
  payments = [], paymentsState = {}, onSupplier, onEdit, onCloseShort, onApprove,
  onPrintSend, onBarcode, onReversePayment,
  onPartialDraft, onPartialConfirm, onPostReceipt, onCancelReceipt,
  partialBusy = false, partialError = null, todayIso = "",
}) {
  const t = useOptionalT();
  const dir = useDir();
  const labels = useStateLabels();
  const [confirming, setConfirming] = useState(null); // receive | cancel | closeShort
  const [closeReason, setCloseReason] = useState("");
  const [entries, setEntries] = useState({});
  const [localError, setLocalError] = useState("");
  const [tab, setTab] = useState("payments");

  useEffect(() => {
    if (open) { setEntries({}); setLocalError(""); setCloseReason(""); setTab("payments"); }
  }, [open, order?.id]);

  if (!order) return null;
  const arrived = ARRIVED.includes(order.receipt);
  const supplierInactive = order.supplierStatus === "inactive";
  const payable = arrived && order.supplierId && !supplierInactive && toMinor(order.balance) > 0;
  const openOrder = OPEN.includes(order.receipt);
  const remainingItems = order.items.filter((it) => (it.remaining ?? 0) > 0);
  const remainingPieces = remainingItems.reduce((s, it) => s + it.remaining, 0);
  const remainingValue = remainingItems.reduce((s, it) => s + it.remaining * Number(it.unitCost || 0), 0);
  const draftReceipts = (receipts ?? []).filter((r) => r.status === "draft");
  const overdueDays = payable && order.dueDate && todayIso ? daysBetweenIso(order.dueDate, todayIso) : null;
  const orderPayments = (payments ?? []).filter((p) => (p.purchase_order_id ?? p.purchaseOrderId) === order.id);
  const reversedIds = new Set((payments ?? []).map((p) => p.reverses_payment_id).filter(Boolean));

  function partialPayload() {
    const built = buildGoodsReceipt(remainingItems.map((it) => ({
      lineId: it.lineId, variantId: it.variantId, remaining: it.remaining,
      good: entries[it.lineId]?.good ?? "", damaged: entries[it.lineId]?.damaged ?? "",
      unitCost: it.unitCost,
    })));
    if (!built.ok) { setLocalError(built.error); return null; }
    setLocalError("");
    return built.payload;
  }

  const receiptStateLabel = (s) =>
    s === "draft" ? t("pur.receiptDraft", "مسودة") : s === "posted" ? t("pur.receiptPosted", "مؤكد") : t("pur.receiptCancelled", "ملغي");

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="flex max-h-[94vh] w-[calc(100vw-1rem)] max-w-5xl flex-col overflow-y-auto scroll-slim lg:overflow-hidden bg-surface-subtle [&>*]:min-w-0">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex flex-wrap items-center gap-2 font-heading text-base">
            {t("pur.invoiceTitle", { number: order.number, _fallback: "فاتورة توريد {number}" })}
            <Pill tone={RECEIPT_TONE[order.receipt]}>{labels.receipt(order.receipt)}</Pill>
            {arrived && order.supplierId && <Pill tone={PAYMENT_TONE[order.payment]}>{labels.payment(order.payment)}</Pill>}
          </DialogTitle>
          <DialogDescription className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {order.supplierId && onSupplier ? (
              <button type="button" className="font-semibold text-primary underline-offset-2 hover:underline" onClick={() => onSupplier(order)}>
                {order.supplierName}
              </button>
            ) : <span>{order.supplierName}</span>}
            <span className="num">{fmtDateLong(order.date)}</span>
            {order.warehouseName && <span>{t("pur.warehouseIn", { name: order.warehouseName, _fallback: "المخزن: {name}" })}</span>}
            {order.supplierInvoiceRef && <span className="num">{t("pur.invoiceRef", "رقم فاتورة المورد")}: {order.supplierInvoiceRef}</span>}
            {order.dueDate && <span className="num">{t("pur.dueOn", { date: fmtDate(order.dueDate), _fallback: "الاستحقاق {date}" })}</span>}
            {overdueDays > 0 && <span className="font-bold text-destructive">{t("pur.overdueBy", { days: fmtInt(overdueDays), _fallback: "متأخرة {days} يوم" })}</span>}
            {order.sentAt && <span className="num">{t("pur.sentAt", { date: fmtDate(order.sentAt), _fallback: "أُرسل {date}" })}</span>}
          </DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="flex min-h-0 flex-col gap-2">
            <div className="scroll-slim min-h-[160px] flex-1 overflow-auto rounded-lg border border-border bg-surface">
              <table className="w-full min-w-[620px] text-sm">
                <thead className="sticky top-0 bg-muted">
                  <tr className="text-xs text-muted-foreground">
                    <th scope="col" className="num h-8 w-10 px-2.5 text-center font-semibold">م</th>
                    <th className="h-8 px-2.5 text-start font-semibold">{t("pur.colItem", "الصنف")}</th>
                    <th className="h-8 px-2.5 text-center font-semibold">{t("pur.colOrdered", "المطلوب")}</th>
                    <th className="h-8 px-2.5 text-center font-semibold">{t("pur.colArrived", "وصل")}</th>
                    <th className="h-8 px-2.5 text-center font-semibold">{t("pur.colRemaining", "المتبقي")}</th>
                    {openOrder && remainingItems.length > 0 && <>
                      <th className="h-8 px-2.5 text-center font-semibold">{t("pur.colGood", "وصل سليم")}</th>
                      <th className="h-8 px-2.5 text-center font-semibold">{t("pur.colDamaged", "وصل تالف")}</th>
                    </>}
                    <th className="h-8 px-2.5 text-start font-semibold">{t("pur.colUnitCost", "سعر القطعة")}</th>
                    <th className="h-8 px-2.5 text-start font-semibold">{t("pur.colLineTotal", "الإجمالي")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {order.items.map((it, index) => (
                    <tr key={`${it.variantId}-${index}`}>
                      <td className="num h-10 px-2.5 text-center text-xs text-muted-foreground">{index + 1}</td>
                      <td className="h-10 px-2.5">
                        <span className="block font-medium leading-tight">{it.name}</span>
                        {(it.color || it.size) && (
                          <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
                            {it.color && <ColorSwatch color={it.color} hex={colorHex(it.color)} showLabel={false} />}
                            {it.color}
                            {it.size && t("pur.sizeWord", { size: it.size, _fallback: "مقاس {size}" })}
                          </span>
                        )}
                      </td>
                      <td className="num h-10 px-2.5 text-center">{fmtInt(it.qty)}</td>
                      <td className="num h-10 px-2.5 text-center">{fmtInt(it.quantityReceived ?? 0)}</td>
                      <td className="num h-10 px-2.5 text-center">{fmtInt(it.remaining ?? 0)}</td>
                      {openOrder && remainingItems.length > 0 && <>
                        <td className="px-1.5 py-1 text-center">
                          {(it.remaining ?? 0) > 0 && (
                            <Input inputMode="numeric" className="num mx-auto h-8 w-20 text-center" placeholder="0"
                              value={entries[it.lineId]?.good ?? ""} aria-label={`${t("pur.colGood", "وصل سليم")} ${it.name}`}
                              onChange={(e) => setEntries((p) => ({ ...p, [it.lineId]: { ...p[it.lineId], good: e.target.value } }))} />
                          )}
                        </td>
                        <td className="px-1.5 py-1 text-center">
                          {(it.remaining ?? 0) > 0 && (
                            <Input inputMode="numeric" className="num mx-auto h-8 w-20 text-center" placeholder="0"
                              value={entries[it.lineId]?.damaged ?? ""} aria-label={`${t("pur.colDamaged", "وصل تالف")} ${it.name}`}
                              onChange={(e) => setEntries((p) => ({ ...p, [it.lineId]: { ...p[it.lineId], damaged: e.target.value } }))} />
                          )}
                        </td>
                      </>}
                      <td className="num h-10 px-2.5">{fmtMoney(it.unitCost)}</td>
                      <td className="num h-10 px-2.5 font-semibold">{fmtMoney(it.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {openOrder && remainingItems.length > 0 && onPartialConfirm && (
              <div className={`${CARD_SOFT} shrink-0 p-3`}>
                <p className="text-xs font-bold">{t("pur.partialTitle", "استلام جزئي — ما وصل فعلًا")}</p>
                <p className="mb-2 text-[11px] text-muted-foreground">{t("pur.partialHint", "السليم يدخل المخزن ومتوسط التكلفة.")}</p>
                {(localError || partialError) && <p role="alert" className={`mb-2 ${ERROR_ALERT}`}>{localError || partialError}</p>}
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" className="min-h-10 font-bold" disabled={partialBusy || !canWrite}
                    onClick={() => { const p = partialPayload(); if (p) onPartialDraft?.(order, p); }}>
                    {t("pur.saveReceiptDraft", "حفظ كمسودة استلام")}
                  </Button>
                  <Button className="min-h-10 font-bold" disabled={partialBusy || !canWrite}
                    onClick={() => { const p = partialPayload(); if (p) onPartialConfirm(order, p); }}>
                    {partialBusy ? t("pur.receiving", "جارٍ الاستلام…") : t("pur.confirmReceipt", "تأكيد الاستلام")}
                  </Button>
                </div>
              </div>
            )}

            {draftReceipts.length > 0 && (
              <div className={`${CARD_SOFT} shrink-0 p-3`}>
                <p className="mb-2 text-xs font-bold">{t("pur.receiptDrafts", "مسودات استلام لم تُؤكَّد بعد")}</p>
                <ul className="space-y-2">
                  {draftReceipts.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                      <span className="num">{r.number} • {fmtInt((r.lines ?? []).reduce((s, l) => s + l.quantity, 0))} {t("pur.pieces", "قطعة")}</span>
                      <span className="flex gap-2">
                        <Button variant="outline" className="min-h-9" disabled={partialBusy || !canWrite} onClick={() => onCancelReceipt?.(r)}>{t("pur.cancelDraft", "إلغاء المسودة")}</Button>
                        <Button className="min-h-9 font-bold" disabled={partialBusy || !canWrite} onClick={() => onPostReceipt?.(r)}>{t("pur.confirmReceipt", "تأكيد الاستلام")}</Button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className={`${CARD_SOFT} shrink-0 p-3`}>
              <div className="mb-2 flex gap-1" role="tablist">
                {[["payments", t("pur.paymentsTab", "الدفعات")], ["receipts", t("pur.receiptsTab", "مستندات الاستلام")]].map(([key, label]) => (
                  <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                    className={`min-h-8 rounded-md border px-3 text-[12px] font-semibold ${tab === key ? "border-primary bg-primary-soft" : "border-border bg-surface"}`}>
                    {label}
                  </button>
                ))}
              </div>
              {tab === "payments" && (
                paymentsState.loading ? <p className="text-sm text-muted-foreground">{t("pur.loadingWord", "جارٍ التحميل…")}</p>
                : paymentsState.error ? <p role="alert" className={ERROR_ALERT}>{t("pur.paymentsLoadError", "تعذّر تحميل الدفعات")}</p>
                : orderPayments.length === 0 ? <p className="py-3 text-center text-sm text-muted-foreground">{t("pur.noPayments", "لا دفعات مسجلة بعد")}</p>
                : (
                  <ul className="scroll-slim max-h-36 space-y-1 overflow-y-auto">
                    {orderPayments.map((p) => (
                      <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <span className="num">{fmtDate(p.paid_on ?? p.date)} • {methodLabel(t, p.method)}{p.cheque_due_date ? ` • ${fmtDate(p.cheque_due_date)}` : ""}{p.reference ? ` • ${p.reference}` : ""}</span>
                        <span className="flex items-center gap-2">
                          <span className="num font-semibold">{fmtMoney(p.amount)}</span>
                          {p.reverses_payment_id && <Pill>{t("pur.reversalBadge", "دفعة عكسية")}</Pill>}
                          {onReversePayment && !p.reverses_payment_id && !reversedIds.has(p.id) && (
                            <Button variant="ghost" className="h-8 px-2 text-[11px]" disabled={!canPay}
                              onClick={() => onReversePayment(p)}>{t("pur.reversePayment", "عكس الدفعة")}</Button>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                )
              )}
              {tab === "receipts" && (
                receiptsState.loading ? <p className="text-sm text-muted-foreground">{t("pur.loadingWord", "جارٍ التحميل…")}</p>
                : receiptsState.error ? <p role="alert" className={ERROR_ALERT}>{t("pur.receiptsLoadError", "تعذّر تحميل مستندات الاستلام")}</p>
                : (receipts ?? []).length === 0 ? <p className="py-3 text-center text-sm text-muted-foreground">{t("pur.noReceipts", "لا مستندات استلام بعد")}</p>
                : (
                  <ul className="scroll-slim max-h-36 space-y-1 overflow-y-auto">
                    {receipts.map((r) => (
                      <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                        <span className="num">{r.number} • {fmtInt((r.lines ?? []).reduce((s, l) => s + l.quantity, 0))} {t("pur.pieces", "قطعة")}</span>
                        <Pill>{receiptStateLabel(r.status)}</Pill>
                      </li>
                    ))}
                  </ul>
                )
              )}
            </div>
          </div>

          <aside className="scroll-slim flex min-h-0 flex-col gap-2 overflow-y-auto">
            <MoneyBlock big label={t("pur.remainingMoney", "المتبقي")} value={arrived && order.supplierId ? fmtMoney(order.balance) : "—"} />
            <div className="grid grid-cols-2 gap-2">
              <MoneyBlock label={t("pur.invoiceTotal", "إجمالي الفاتورة")} value={fmtMoney(order.grandTotal ?? order.total)} />
              <MoneyBlock label={t("pur.paid", "المدفوع")} value={arrived && order.supplierId ? fmtMoney(order.paid) : "—"} tone="text-success" />
            </div>
            {order.vatAmount != null && (
              <p className={`${STRIP} num px-3 py-2 text-[12px]`}>{t("pur.vatPreview", "الضريبة")}: {fmtMoney(order.vatAmount)}{order.vatRate != null ? ` (${order.vatRate}%)` : ""}</p>
            )}
            {order.note && <p className={`${STRIP} px-3 py-2 text-xs text-muted-foreground`}>{order.note}</p>}
            {!order.supplierId && arrived && <p className={`${STRIP} px-3 py-2 text-xs text-muted-foreground`}>{t("pur.noSupplierNote", "هذه البضاعة وصلت دون مورد مسجل")}</p>}
            {order.receipt === "received" && order.supplierId && (
              <p className="text-[11px] text-muted-foreground">{t("pur.receivedNoCancel", "لا يمكن إلغاء الفاتورة المستلمة")}</p>
            )}
            {error && <p role="alert" className={ERROR_ALERT}>{error}</p>}

            <div className="mt-auto flex flex-col gap-2">
              {order.receipt === "draft" && onApprove && (
                <Button className="min-h-11 font-bold" disabled={busy || !canWrite}
                  title={canWrite ? undefined : t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل التوريدات.")}
                  onClick={() => onApprove(order)}>{t("pur.approve", "اعتماد الطلب")}</Button>
              )}
              {supplierInactive && arrived && toMinor(order.balance) > 0 && (
                <p className={`${STRIP} px-3 py-2 text-xs font-semibold text-muted-foreground`}>
                  {t("pur.supplierInactivePay", "هذا المورد موقوف — فعّله قبل تسجيل دفعة")}
                </p>
              )}
              {payable && (
                <Button className="min-h-11 font-bold" disabled={busy || !canPay}
                  title={canPay ? undefined : t("pur.readOnlyPay", "تسجيل الدفعات يتطلب صلاحية دفع الموردين")}
                  onClick={() => onPay(order)}>{t("pur.pay", "تسجيل دفعة")}</Button>
              )}
              {openOrder && remainingItems.length > 0 && (
                <Button variant={payable ? "outline" : "default"} className="min-h-10 font-bold" disabled={busy || !canWrite}
                  onClick={() => setConfirming("receive")}>
                  {order.receipt === "partially_received" ? t("pur.receiveRest", "استلام الباقي كله") : t("pur.receiveAll", "استلام الكل")}
                </Button>
              )}
              <div className="grid grid-cols-2 gap-2">
                {onPrintSend && (
                  <Button variant="outline" className="min-h-10" onClick={() => onPrintSend(order)}>
                    <Printer className="h-4 w-4" />{t("pur.printSend", "طباعة / إرسال الطلب")}
                  </Button>
                )}
                {onBarcode && arrived && (
                  <Button variant="outline" className="min-h-10" onClick={() => onBarcode(order)}>
                    <Barcode className="h-4 w-4" />{t("pur.barcodeHandoff", "باركود المستلم")}
                  </Button>
                )}
                {onEdit && order.receipt === "draft" && (
                  <Button variant="outline" className="min-h-10" disabled={!canWrite} onClick={() => onEdit(order)}>
                    <Pencil className="h-4 w-4" />{t("pur.editDraft", "تعديل المسودة")}
                  </Button>
                )}
                {onCloseShort && order.receipt === "partially_received" && remainingItems.length > 0 && (
                  <Button variant="outline" className="min-h-10" disabled={busy || !canWrite} onClick={() => setConfirming("closeShort")}>
                    {t("pur.closeShort", "إقفال على الناقص")}
                  </Button>
                )}
              </div>
              {openOrder && order.receipt !== "partially_received" && (
                <Button variant="ghost" className="min-h-9 text-destructive" disabled={busy || !canWrite}
                  onClick={() => setConfirming("cancel")}>{t("pur.cancelInvoice", "إلغاء الفاتورة")}</Button>
              )}
              {!canWrite && <p className="text-[11px] font-semibold text-muted-foreground">{t("pur.readOnlyNote", "الاستلام والإلغاء والدفع محتاجين صلاحية من صاحب المحل — العرض فقط.")}</p>}
            </div>
          </aside>
        </div>

        <ConfirmDialog
          open={confirming === "receive" || confirming === "cancel"}
          onOpenChange={(next) => !next && setConfirming(null)}
          title={confirming === "receive"
            ? t("pur.confirmReceiveTitle", { number: order.number, _fallback: "استلام بضاعة الفاتورة {number}؟" })
            : t("pur.confirmCancelTitle", { number: order.number, _fallback: "إلغاء الفاتورة {number}؟" })}
          description={confirming === "receive"
            ? t("pur.confirmReceiveBody", "ستدخل البضاعة المخزن وتدخل تكلفتها في متوسط تكلفة الأصناف.")
            : t("pur.confirmCancelBody", "الفاتورة المسودة هتتلغي ومش هتدخل أي بضاعة أو تكلفة.")}
          confirmLabel={confirming === "receive" ? t("pur.confirmReceive", "استلام البضاعة") : t("pur.cancelInvoice", "إلغاء الفاتورة")}
          tone={confirming === "receive" ? "primary" : "danger"}
          onConfirm={() => {
            const action = confirming;
            setConfirming(null);
            if (action === "receive") onReceive(order);
            else onCancel(order);
          }}
        />
        <ConfirmDialog
          open={confirming === "closeShort"}
          onOpenChange={(next) => !next && setConfirming(null)}
          title={t("pur.closeShortTitle", { number: order.number, _fallback: "إقفال {number} على الناقص؟" })}
          description={t("pur.closeShortBody", { pieces: fmtInt(remainingPieces), amount: fmtMoney(String(remainingValue)), _fallback: "المتبقي {pieces} قطعة بقيمة {amount} لن يصل ولن يُدفع ثمنه." })}
          confirmLabel={t("pur.closeShort", "إقفال على الناقص")}
          tone="danger"
          onConfirm={() => { setConfirming(null); onCloseShort?.(order, closeReason); }}
        >
          <Input value={closeReason} onChange={(e) => setCloseReason(e.target.value)} maxLength={255}
            placeholder={t("pur.closeReasonPh", "المورد أكد عدم الشحن / تم الاتفاق على خصم…")}
            aria-label={t("pur.closeReason", "السبب")} />
        </ConfirmDialog>
      </DialogContent>
    </Dialog>
  );
}
