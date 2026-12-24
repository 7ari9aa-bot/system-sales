import { useEffect, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { buildPayment, parsePayment } from "@/cashier/api/purchasingAdapter";
import { shopToday } from "@/cashier/lib/period";
import { fmtMoney } from "@/cashier/lib/format";
import { toMinor } from "@/cashier/api/money";
import { useOptionalT } from "@/lib/i18n";
import { ERROR_ALERT, useDir } from "@/cashier/components/purchases/purchaseUi";

// Record a supplier payment: on one invoice or on account. Cash from the
// drawer writes its drawer-out in the same transaction; a postdated cheque
// carries its due date so it can be chased.
export default function SupplierPaymentDialog({ open, onOpenChange, supplier, order, onSubmit, pending, error, sessionId = null }) {
  const t = useOptionalT();
  const dir = useDir();
  // Cap is the NET balance either way: the invoice's, or the supplier's
  // whole balance for an on-account payment (never uncapped).
  const owed = order ? order.balance : (supplier?.balance ?? null);
  const inactive = supplier?.status === "inactive";
  const [form, setForm] = useState({ amount: "", method: "cash", note: "", fromDrawer: false, chequeDueDate: "", reference: "", paidOn: shopToday() });
  const [localError, setLocalError] = useState("");

  useEffect(() => {
    if (!open) return;
    setForm({ amount: owed && toMinor(owed) > 0 ? owed : "", method: "cash", note: "", fromDrawer: Boolean(sessionId), chequeDueDate: "", reference: "", paidOn: shopToday() });
    setLocalError("");
  }, [open, owed, sessionId]);

  if (!supplier) return null;
  const set = (field, value) => setForm((prev) => ({ ...prev, [field]: value }));
  const amount = parsePayment(form.amount);
  const methods = [
    ["cash", t("pur.methodCash", "نقدي")],
    ["bank_transfer", t("pur.methodBank", "تحويل بنكي")],
    ["wallet", t("pur.methodWallet", "محفظة إلكترونية")],
    ["card", t("pur.methodCard", "بطاقة")],
    ["cheque", t("pur.methodCheque", "شيك آجل")],
  ];

  function submit() {
    const built = buildPayment(
      { supplierId: supplier.id, supplierStatus: supplier.status, orderId: order?.id, ...form },
      { owed, sessionId, todayIso: shopToday() },
    );
    if (!built.ok) return setLocalError(built.error);
    setLocalError("");
    onSubmit(built.payload);
  }

  const shown = localError || error;
  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent dir={dir} className="max-h-[92vh] w-[calc(100vw-1rem)] max-w-md overflow-y-auto scroll-slim bg-surface-subtle">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{t("pur.paymentFor", { name: supplier.name, _fallback: "دفعة لـ {name}" })}</DialogTitle>
          <DialogDescription>
            {order
              ? t("pur.paymentOnInvoice", { number: order.number, amount: fmtMoney(order.balance), _fallback: "على الفاتورة {number}. المتبقي {amount}." })
              : t("pur.paymentOnAccount", { amount: fmtMoney(supplier.balance), _fallback: "على حساب المورد. المستحق الحالي {amount}." })}
          </DialogDescription>
        </DialogHeader>
        {inactive && <p role="alert" className={ERROR_ALERT}>{t("pur.supplierInactivePay", "هذا المورد موقوف — فعّله قبل تسجيل دفعة")}</p>}
        <div className="grid gap-3">
          <div>
            <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.amount", "المبلغ")}</Label>
            <Input inputMode="decimal" className="num" value={form.amount} onChange={(e) => set("amount", e.target.value)}
              placeholder="0.00" autoFocus aria-label={t("pur.amount", "المبلغ")} />
          </div>
          <div>
            <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.method", "طريقة الدفع")}</Label>
            <Select value={form.method} onValueChange={(v) => set("method", v)}>
              <SelectTrigger aria-label={t("pur.method", "طريقة الدفع")}><SelectValue /></SelectTrigger>
              <SelectContent>
                {methods.map(([key, label]) => <SelectItem key={key} value={key}>{label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.paidOn", "تاريخ الدفع")}</Label>
              <Input type="date" className="num" max={shopToday()} value={form.paidOn} onChange={(e) => set("paidOn", e.target.value)}
                aria-label={t("pur.paidOn", "تاريخ الدفع")} />
            </div>
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.paymentReference", "مرجع الدفعة (اختياري)")}</Label>
              <Input className="num" maxLength={64} value={form.reference} onChange={(e) => set("reference", e.target.value)}
                placeholder={t("pur.paymentReferencePh", "رقم التحويل / الشيك")} aria-label={t("pur.paymentReference", "مرجع الدفعة (اختياري)")} />
            </div>
          </div>
          {form.method === "cheque" && (
            <div>
              <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.chequeDue", "تاريخ استحقاق الشيك")}</Label>
              <Input type="date" className="num" min={form.paidOn || shopToday()} value={form.chequeDueDate} onChange={(e) => set("chequeDueDate", e.target.value)}
                aria-label={t("pur.chequeDue", "تاريخ استحقاق الشيك")} />
            </div>
          )}
          {form.method === "cash" && (
            <label className="flex cursor-pointer items-start gap-3 rounded-md border border-border bg-surface px-3 py-2 text-[12px]">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-primary"
                checked={Boolean(form.fromDrawer) && Boolean(sessionId)} disabled={!sessionId}
                onChange={(e) => set("fromDrawer", e.target.checked)} />
              <span>
                <span className="font-semibold">{t("pur.fromDrawer", "الدفع من درج الوردية المفتوحة")}</span>
                <span className="block text-[11px] text-muted-foreground">
                  {sessionId ? t("pur.fromDrawerHint", "هيتسجّل خروج نقدي من الدرج") : t("pur.noDrawerHint", "لا توجد وردية مفتوحة")}
                </span>
              </span>
            </label>
          )}
          <div>
            <Label className="mb-1 block text-xs text-muted-foreground">{t("pur.note", "ملاحظة (اختياري)")}</Label>
            <Input value={form.note} maxLength={255} onChange={(e) => set("note", e.target.value)} aria-label={t("pur.note", "ملاحظة (اختياري)")} />
          </div>
        </div>
        {shown && <p role="alert" className={ERROR_ALERT}>{shown}</p>}
        <DialogFooter className="flex-wrap gap-3 sm:justify-between">
          <p className="num text-xs text-muted-foreground">{t("pur.amount", "المبلغ")}: <span className="font-bold text-foreground">{amount ? fmtMoney(amount) : "—"}</span></p>
          <div className="flex gap-2">
            <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("pur.back", "رجوع")}</Button>
            <Button className="font-bold" disabled={pending || inactive} onClick={submit}>
              {pending ? t("pur.recording", "جارٍ التسجيل…") : t("pur.recordPayment", "تسجيل الدفعة")}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
