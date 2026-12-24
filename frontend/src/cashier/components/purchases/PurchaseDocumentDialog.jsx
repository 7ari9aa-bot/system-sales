import { useState } from "react";
import { Barcode, MessageCircle, Printer } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { LabelCard, LabelPrintArea, PAPER_SIZES, labelPrintStyles, useLabelPrinting } from "@/cashier/components/labels/LabelPrintArea";
import { purchasingErrorMessage } from "@/cashier/api/purchasingAdapter";
import { useAssignMissingBarcodes, useBarcodeLabels, usePurchaseDocument } from "@/cashier/api/usePurchasing";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { useBarcodeFormat, usePersistedLabelChoices } from "@/cashier/lib/useBarcodeFormat";
import { CARD_SOFT, ERROR_ALERT, STRIP, WARN_ALERT, useDir } from "./purchaseUi";

// A draft (or already sent) order may go to the supplier — there is no
// approval step; a received/cancelled document is history.
const SENDABLE = ["draft", "sent"];

/**
 * Print / send preview for one purchase document. Totals and the WhatsApp
 * text come from the server document (goods, discount, VAT, freight,
 * grand total) so paper, message and ledger can never disagree. Nothing
 * is auto-sent: WhatsApp opens with the text ready and the person taps
 * send; "mark sent" only records it, and re-sending is counted.
 */
export function PurchaseDocumentDialog({ open, onOpenChange, order, supplierPhone = "", onMarkSent, busy = false, canWrite = true }) {
  const t = useOptionalT();
  const dir = useDir();
  const [whatsappOpened, setWhatsappOpened] = useState(false);
  const docQuery = usePurchaseDocument(order?.id, { enabled: open && Boolean(order?.id) });
  if (!order) return null;
  const doc = docQuery.data ?? null;
  const status = doc?.status ?? order.receipt;
  const sendable = SENDABLE.includes(status);
  const sentCount = doc?.sent_count ?? order.sentCount ?? 0;
  const phone = doc?.supplier?.phone ?? supplierPhone;
  const lines = doc?.lines ?? (order.items ?? []).map((it) => ({
    product_name: it.name, color: it.color, size: it.size,
    quantity: it.qty, unit_cost: it.unitCost, line_total: it.total,
  }));
  const goodsTotal = doc?.goods_total ?? order.total;
  const discount = doc?.discount_amount ?? order.discountAmount ?? "0.00";
  const vat = doc?.vat_amount ?? order.vatAmount ?? "0.00";
  const vatRate = doc?.vat_rate ?? order.vatRate;
  const vatIncluded = doc?.vat_included ?? order.vatIncluded;
  const freight = doc?.freight_amount ?? order.freightAmount ?? "0.00";
  const grandTotal = doc?.grand_total ?? order.grandTotal ?? order.total;
  const whatsappUrl = doc?.whatsapp_url ?? null;
  const hasMoney = (v) => Number(v) > 0;
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) setWhatsappOpened(false); onOpenChange(next); }}>
      <DialogContent dir={dir} className="flex max-h-[92vh] w-[calc(100vw-1rem)] max-w-2xl flex-col overflow-hidden bg-surface-subtle">
        <DialogHeader className="shrink-0">
          <DialogTitle className="font-heading text-base">{t("pur.docTitle", "مستند طلب التوريد")} {order.number}</DialogTitle>
          <DialogDescription>{t("pur.docPreviewHint", "معاينة قبل أي إرسال — لا شيء يُرسل تلقائيًا أبدًا.")}</DialogDescription>
        </DialogHeader>
        {docQuery.isError && <p role="alert" className={ERROR_ALERT}>{purchasingErrorMessage(docQuery.error)}</p>}
        <div className="scroll-slim min-h-0 flex-1 overflow-auto">
          <div id="purchase-document" className={`${CARD_SOFT} space-y-2 p-4`}>
            <p className="font-heading text-base font-bold">{t("pur.invoiceTitle", { number: order.number, _fallback: "فاتورة توريد {number}" })}</p>
            <p className="text-sm">{doc?.supplier?.name ?? order.supplierName}{phone ? ` • ${phone}` : ""} • <span className="num">{doc?.order_date ?? order.date}</span></p>
            {(doc?.expected_at ?? order.expectedAt) && <p className="num text-[12px] text-muted-foreground">{t("pur.expectedAt", "التسليم المتوقع")}: {doc?.expected_at ?? order.expectedAt}</p>}
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-muted-foreground">
                  <th className="px-2 py-1 text-start font-semibold">{t("pur.colItem", "الصنف")}</th>
                  <th className="px-2 py-1 text-center font-semibold">{t("pur.colQty", "الكمية")}</th>
                  <th className="px-2 py-1 text-start font-semibold">{t("pur.colUnitCost", "سعر القطعة")}</th>
                  <th className="px-2 py-1 text-start font-semibold">{t("pur.colLineTotal", "الإجمالي")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {lines.map((it, i) => (
                  <tr key={i}>
                    <td className="px-2 py-1 font-medium">{[it.product_name, it.color, it.size].filter(Boolean).join(" · ")}</td>
                    <td className="num px-2 py-1 text-center">{fmtInt(it.quantity)}</td>
                    <td className="num px-2 py-1">{fmtMoney(it.unit_cost)}</td>
                    <td className="num px-2 py-1 font-semibold">{fmtMoney(it.line_total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="space-y-1 border-t border-border pt-2 text-sm">
              <p className="num flex justify-between"><span>{t("pur.goodsTotal", "قيمة البضاعة")}</span><span>{fmtMoney(goodsTotal)}</span></p>
              {hasMoney(discount) && <p className="num flex justify-between text-muted-foreground"><span>{t("pur.discountAmount", "خصم الفاتورة")}</span><span>-{fmtMoney(discount)}</span></p>}
              {hasMoney(vat) && (
                <p className="num flex justify-between text-muted-foreground">
                  <span>{t("pur.vatPreview", "الضريبة")}{vatRate ? ` ${vatRate}%` : ""}{vatIncluded ? ` (${t("pur.vatIncluded", "داخل الأسعار")})` : ""}</span>
                  <span>{fmtMoney(vat)}</span>
                </p>
              )}
              {hasMoney(freight) && <p className="num flex justify-between text-muted-foreground"><span>{t("pur.freightAmount", "شحن / نقل")}</span><span>{fmtMoney(freight)}</span></p>}
              <p className="num flex justify-between font-bold"><span>{t("pur.grandTotal", "الإجمالي مع الضريبة")}</span><span>{fmtMoney(grandTotal)}</span></p>
            </div>
            {(doc?.due_date ?? order.dueDate) && <p className="num text-[12px] text-muted-foreground">{t("pur.dueOn", { date: doc?.due_date ?? order.dueDate, _fallback: "الاستحقاق {date}" })}</p>}
            {(doc?.note ?? order.note) && <p className="text-[12px] text-muted-foreground">{doc?.note ?? order.note}</p>}
            {sentCount > 0 && (
              <p className="num text-[12px] text-muted-foreground">
                {t("pur.sentCount", { count: fmtInt(sentCount), _fallback: "أُرسل {count} مرة" })}
                {doc?.sent_at ? ` • ${doc.sent_at.slice(0, 10)}` : ""}
              </p>
            )}
          </div>
        </div>
        <style>{`@media print { body * { visibility: hidden !important; } #purchase-document, #purchase-document * { visibility: visible !important; } #purchase-document { position: fixed; inset: 0; } }`}</style>
        {!sendable && (
          <p className={WARN_ALERT}>
            {t("pur.notSendable", "هذا المستند لا يُرسل للمورد في حالته الحالية")}
          </p>
        )}
        {sendable && !whatsappUrl && !docQuery.isLoading && <p className={WARN_ALERT}>{t("pur.noPhone", "لا رقم هاتف للمورد")}</p>}
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button variant="outline" onClick={() => window.print()}>
            <Printer className="h-4 w-4" />{t("pur.print", "طباعة")}
          </Button>
          <Button variant="outline" disabled={!sendable || !whatsappUrl}
            onClick={() => { setWhatsappOpened(true); window.open(whatsappUrl, "_blank", "noopener"); }}>
            <MessageCircle className="h-4 w-4" />{t("pur.sendWhatsApp", "إرسال واتساب")}
          </Button>
          {onMarkSent && sendable && (
            <Button className="ms-auto font-bold" disabled={busy || !canWrite}
              onClick={() => onMarkSent(order, whatsappOpened ? "whatsapp" : "manual")}>
              {sentCount > 0 ? t("pur.markResent", "تعليم كأُعيد إرساله") : t("pur.markSent", "تعليم كمُرسل")}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Barcode handoff: labels come from the server (copies = GOOD quantity
 * received, never ordered/damaged/quarantined). Variants without a
 * barcode are named and can be assigned shop barcodes server-side;
 * a SKU is never printed as if it were a barcode.
 */
export function BarcodeHandoffDialog({ open, onOpenChange, order, shopName = "", canWrite = true }) {
  const t = useOptionalT();
  const dir = useDir();
  // The shop's saved label choices (size, price, shop, format) — the same
  // ones the labels page opens on; changing size here saves it back too.
  const { labelSize: paper, setLabelSize: setPaper, showPrice, showShop } = usePersistedLabelChoices(open);
  const format = useBarcodeFormat(open);
  const { printing, print } = useLabelPrinting();
  const labelsQuery = useBarcodeLabels(order?.id, { enabled: open && Boolean(order?.id) });
  const assign = useAssignMissingBarcodes();
  const queue = labelsQuery.data ?? [];
  const printable = queue.filter((row) => row.barcode);
  const missing = queue.filter((row) => row.needsBarcode || !row.barcode);
  const labels = printable.flatMap((row) =>
    Array.from({ length: row.qty }, (_, i) => ({
      key: `${row.variantId}-${i}`,
      productName: row.productName,
      color: row.color,
      size: row.size,
      barcode: row.barcode,
      sku: row.sku,
      sellPrice: row.sellPrice,
    })),
  );
  if (!order) return null;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="flex max-h-[92vh] w-[calc(100vw-1rem)] max-w-2xl flex-col overflow-hidden bg-surface-subtle">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2 font-heading text-base">
            <Barcode className="h-5 w-5 text-primary" />
            {t("pur.barcodeTitle", "باركود البضاعة المستلمة")} — {order.number}
          </DialogTitle>
          <DialogDescription>{t("pur.barcodeHint", "عدد الملصقات = المستلم السليم فقط، لا المطلوب.")}</DialogDescription>
        </DialogHeader>
        {labelsQuery.isLoading ? (
          <p className={`${STRIP} px-3 py-6 text-center text-sm text-muted-foreground`}>{t("pur.loadingWord", "جارٍ التحميل…")}</p>
        ) : labelsQuery.isError ? (
          <p role="alert" className={ERROR_ALERT}>{purchasingErrorMessage(labelsQuery.error)}</p>
        ) : queue.length === 0 ? (
          <p className={`${STRIP} px-3 py-6 text-center text-sm text-muted-foreground`}>{t("pur.noBarcodeRows", "لا كمية مستلمة سليمة بعد")}</p>
        ) : (
          <>
            <div className="scroll-slim min-h-0 flex-1 overflow-auto rounded-lg border border-border bg-surface">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-muted">
                  <tr className="text-xs text-muted-foreground">
                    <th className="px-2.5 py-1.5 text-start font-semibold">{t("pur.colItem", "الصنف")}</th>
                    <th className="px-2.5 py-1.5 text-center font-semibold">{t("pur.colArrived", "وصل")}</th>
                    <th className="px-2.5 py-1.5 text-start font-semibold">Barcode</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {queue.map((row) => (
                    <tr key={row.variantId}>
                      <td className="px-2.5 py-1.5 font-medium">{[row.productName, row.color, row.size].filter(Boolean).join(" · ")}</td>
                      <td className="num px-2.5 py-1.5 text-center font-semibold">{fmtInt(row.qty)}</td>
                      <td className="num px-2.5 py-1.5 text-[12px]">{row.barcode || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {missing.length > 0 && (
              <div className="flex flex-wrap items-center gap-2">
                <p className={WARN_ALERT}>{t("pur.barcodeMissing", { count: fmtInt(missing.length), _fallback: "{count} تركيبة بلا باركود" })}</p>
                <Button variant="outline" className="min-h-9 font-bold" disabled={!canWrite || assign.isPending}
                  onClick={() => assign.mutate(
                    { slot: `assign-barcodes:${order.id}`, id: order.id },
                    {
                      onSuccess: () => toast.success(t("pur.barcodesAssigned", "تم تعيين باركود للتركيبات الناقصة")),
                      onError: (e) => toast.error(purchasingErrorMessage(e)),
                    },
                  )}>
                  <Barcode className="h-4 w-4" />
                  {assign.isPending ? t("pur.assigningBarcodes", "جارٍ التعيين…") : t("pur.assignBarcodes", "تعيين باركود للناقص")}
                </Button>
              </div>
            )}
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <div className="flex gap-1" role="radiogroup" aria-label={t("pur.print", "طباعة")}>
                {PAPER_SIZES.map((p) => (
                  <button key={p.key} type="button" role="radio" aria-checked={paper === p.key} onClick={() => setPaper(p.key)}
                    className={`min-h-8 rounded-md border px-2 text-[11px] font-semibold ${paper === p.key ? "border-primary bg-primary-soft" : "border-border bg-surface"}`}>
                    {p.label}
                  </button>
                ))}
              </div>
              <Button className="ms-auto font-bold" disabled={labels.length === 0} onClick={print}>
                <Printer className="h-4 w-4" />
                {t("pur.printLabels", { count: fmtInt(labels.length), _fallback: "طباعة {count} ملصق" })}
              </Button>
            </div>
            {printable[0] && (
              <div className="shrink-0">
                <LabelCard label={{ ...printable[0], barcode: printable[0].barcode }} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} className="mx-auto w-44" />
              </div>
            )}
            <style>{labelPrintStyles(paper)}</style>
            {printing && <LabelPrintArea labels={labels} shopName={shopName} showShop={showShop} showPrice={showPrice} format={format} />}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
