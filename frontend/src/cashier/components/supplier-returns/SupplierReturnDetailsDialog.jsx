import { useEffect, useState } from "react";
import { Copy, Printer } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { RETURN_STATUS_LABEL, SETTLEMENT_LABEL, returnDocumentText } from "@/cashier/api/purchasingAdapter";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { fmtDateLong } from "@/cashier/lib/fmtDateLong";
import { useOptionalT } from "@/lib/i18n";

// أثر التسوية بجملة واحدة صريحة — لا رقم بلا معنى.
const EFFECT = {
  credit: "خصم من الحساب: عند قبول المورد تقل قيمة هذا المرتجع من المستحق له. لا حركة على الدرج.",
  cash: "استرداد نقدي: عند قبول المورد يدخل المبلغ درج الوردية المفتوحة. المستحق للمورد لا يتغير بهذا المبلغ.",
  replace: "استبدال: لا مال يتحرك. البضاعة البديلة تدخل من المشتريات، ونربط فاتورتها هنا عند وصولها.",
};

// تفاصيل مرتجع واحد: بنود، قرار جزئي، إلغاء، إذن إرجاع للطباعة/واتساب
// (معاينة ونسخ فقط — لا إرسال تلقائي)، وربط فاتورة البديل.
export default function SupplierReturnDetailsDialog({
  ret, open, onOpenChange, canWrite, busy, orders = [],
  onAccept, onReject, onCancel, onLinkReplacement,
}) {
  const t = useOptionalT();
  const [accepted, setAccepted] = useState({});
  const [replacementId, setReplacementId] = useState("");

  useEffect(() => {
    if (!open || !ret) return;
    setAccepted(Object.fromEntries(ret.items.map((i) => [i.variantId, String(i.qty)])));
    setReplacementId(ret.replacementOrderId ?? "");
  }, [open, ret]);

  if (!ret) return null;
  const inReview = ret.status === "review";
  const supplierOrders = orders.filter((o) => o.supplierId === ret.supplierId);

  function acceptPartial() {
    const lines = ret.items.map((i) => ({
      variantId: i.variantId,
      acceptedQty: Number.parseInt(accepted[i.variantId] ?? "", 10),
    }));
    if (lines.some((l, idx) => !Number.isInteger(l.acceptedQty) || l.acceptedQty < 0 || l.acceptedQty > ret.items[idx].qty)) {
      toast.error(t("sret.partialInvalid", "الكمية المقبولة لكل بند بين صفر والكمية المرسلة."));
      return;
    }
    onAccept(ret, lines);
  }

  function printNote() {
    const text = returnDocumentText(ret);
    const win = window.open("", "_blank", "width=720,height=900");
    if (!win) { toast.error(t("sret.printBlocked", "المتصفح منع نافذة الطباعة — انسخ رسالة واتساب بدلًا منها.")); return; }
    win.document.write(
      `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>${ret.number}</title>` +
      `<style>body{font-family:Tahoma,Arial,sans-serif;padding:32px;line-height:2}pre{white-space:pre-wrap;font-family:inherit;font-size:15px}</style></head>` +
      `<body><pre>${text.replace(/</g, "&lt;")}</pre><script>window.print()</` + `script></body></html>`,
    );
    win.document.close();
  }

  async function copyWhatsApp() {
    try {
      await navigator.clipboard.writeText(returnDocumentText(ret));
      toast.success(t("sret.copied", "نُسخت رسالة المرتجع — الصقها في واتساب المورد بنفسك."));
    } catch {
      toast.error(t("sret.copyFailed", "تعذّر النسخ من المتصفح."));
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-h-[92vh] max-w-2xl overflow-y-auto bg-white">
        <DialogHeader>
          <DialogTitle className="num font-heading text-base">{ret.number}</DialogTitle>
          <DialogDescription>
            {ret.supplierName} · {ret.orderId ? `فاتورة ${ret.poNumber}` : t("sret.noInvoice", "بدون فاتورة")}
            {" · "}{fmtDateLong(ret.date)} · {RETURN_STATUS_LABEL[ret.status] ?? ret.status}
          </DialogDescription>
        </DialogHeader>

        <p className="rounded-lg bg-primary-soft px-3 py-2 text-[13px]">
          <b>{t("sret.effectTitle", "أثر التسوية")}:</b> {EFFECT[ret.settlement]}
        </p>

        <div>
          <Label className="mb-1.5 block text-xs font-semibold text-muted-foreground">{t("sret.lines", "البنود")}</Label>
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="border-b border-border text-start text-[11px] text-muted-foreground">
                <th className="py-1.5 text-start">{t("sret.lineItem", "الصنف")}</th>
                <th className="py-1.5 text-center">{t("sret.colQty", "الكمية")}</th>
                <th className="py-1.5 text-left">{t("sret.unitCost", "سعر الشراء")}</th>
                <th className="py-1.5 text-left">{t("sret.lineValue", "القيمة")}</th>
                <th className="py-1.5 text-center">{t("sret.acceptedQty", "المقبول")}</th>
              </tr>
            </thead>
            <tbody>
              {ret.items.map((i) => (
                <tr key={i.variantId} className="border-b border-border">
                  <td className="py-1.5 font-semibold">{[i.name, i.color, i.size].filter(Boolean).join(" — ")}</td>
                  <td className="num py-1.5 text-center">{fmtInt(i.qty)}</td>
                  <td className="num py-1.5 text-left">{fmtMoney(i.unitCost)}</td>
                  <td className="num py-1.5 text-left font-semibold">{fmtMoney(i.total)}</td>
                  <td className="py-1.5 text-center">
                    {inReview && canWrite ? (
                      <Input inputMode="numeric" className="num mx-auto h-8 w-20 text-center"
                        aria-label={`${t("sret.acceptedQty", "المقبول")} ${i.name}`}
                        value={accepted[i.variantId] ?? ""}
                        onChange={(e) => setAccepted((prev) => ({ ...prev, [i.variantId]: e.target.value }))} />
                    ) : (
                      <span className="num">{i.acceptedQty === null ? "—" : fmtInt(i.acceptedQty)}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="num mt-2 text-sm">
            {t("sret.returnValue", "قيمة المرتجع")}: <b>{fmtMoney(ret.amount)}</b>
            {" · "}{SETTLEMENT_LABEL[ret.settlement]}
          </p>
          {ret.note ? <p className="mt-1 text-[13px] text-muted-foreground">{ret.note}</p> : null}
          {ret.decidedAt ? (
            <p className="num mt-1 text-[12px] text-muted-foreground">
              {t("sret.decidedOn", "تاريخ القرار")}: {fmtDate(ret.decidedAt)}
            </p>
          ) : null}
        </div>

        {ret.settlement === "replace" && (ret.status === "accepted" || ret.status === "partial") ? (
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <Label className="mb-1.5 block text-xs font-semibold text-muted-foreground">
                {t("sret.replacementInvoice", "فاتورة البديل")}
              </Label>
              <Select value={replacementId || "none"} onValueChange={(v) => setReplacementId(v === "none" ? "" : v)}>
                <SelectTrigger className="bg-white">
                  <SelectValue placeholder={t("sret.replacementAwaitingPick", "بانتظار البديل — اختر فاتورته عند وصولها")} />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">{t("sret.replacementAwaiting", "بانتظار البديل")}</SelectItem>
                  {supplierOrders.map((o) => <SelectItem key={o.id} value={o.id}>{o.number}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <Button variant="outline" disabled={!canWrite || busy}
              onClick={() => onLinkReplacement(ret, replacementId || null)}>
              {t("sret.linkReplacement", "ربط البديل")}
            </Button>
          </div>
        ) : null}

        <DialogFooter className="flex-wrap gap-2 sm:justify-start">
          {inReview ? (
            <>
              <Button className="font-bold" disabled={!canWrite || busy} onClick={() => onAccept(ret, null)}>
                {t("sret.acceptAll", "قبول المورد كليًا")}
              </Button>
              <Button variant="outline" disabled={!canWrite || busy} onClick={acceptPartial}>
                {t("sret.acceptPartial", "قبول بالكميات أعلاه")}
              </Button>
              <Button variant="outline" className="text-rose-700" disabled={!canWrite || busy} onClick={() => onReject(ret)}>
                {t("sret.rejectAll", "رفض المورد")}
              </Button>
              <Button variant="outline" disabled={!canWrite || busy} onClick={() => onCancel(ret)}>
                {t("sret.cancelReturn", "إلغاء المرتجع")}
              </Button>
            </>
          ) : null}
          <Button variant="outline" onClick={printNote}>
            <Printer className="h-4 w-4" />{t("sret.printNote", "طباعة إذن الإرجاع")}
          </Button>
          <Button variant="outline" onClick={copyWhatsApp}>
            <Copy className="h-4 w-4" />{t("sret.copyWhatsApp", "نسخ رسالة واتساب")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
