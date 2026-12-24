import { useState } from "react";
import { Truck } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import { toMinor } from "@/cashier/api/money";
import { orderOwes } from "@/cashier/api/purchasingAdapter";
import { usePayablesAging } from "@/cashier/api/usePurchasing";
import { fmtDate, fmtInt, fmtMoney, fmtMoneyDeduction } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";
import { MoneyBlock, PAYMENT_TONE, Pill, RECEIPT_TONE, STRIP, methodLabel, useDir, useStateLabels } from "@/cashier/components/purchases/purchaseUi";

const ARRIVED = ["received", "partially_received", "closed_short"];

/**
 * Supplier profile (deep-linked ?supplier=<id> from Purchases, also opened
 * from Suppliers): contact facts, ONE tab table at a time (invoices /
 * returns / payments), account column fixed at the side with the owed
 * amount biggest. Partial receipts count and can be paid here exactly as
 * in the invoice profile — one rule in both places. Invoice rows
 * cross-link to the invoice profile.
 */
export default function SupplierHistoryDialog({
  open, onOpenChange, supplier, orders = [], returns = [], payments = [],
  onPay, onInvoice, onReversePayment, canWrite = true, canPay = true, todayIso = "",
}) {
  const t = useOptionalT();
  const dir = useDir();
  const labels = useStateLabels();
  const [tab, setTab] = useState("invoices");
  // Aging from the server (net FIFO balances for this supplier), not a
  // local re-aging of whatever orders happen to be loaded.
  const agingQuery = usePayablesAging({ supplierId: supplier?.id ?? "", enabled: open && Boolean(supplier?.id) });
  if (!supplier) return null;
  const mine = orders.filter((o) => o.supplierId === supplier.id && o.receipt !== "cancelled");
  const myReturns = returns.filter((r) => r.supplierId === supplier.id);
  const myPayments = (payments ?? []).filter((p) => (p.supplier_id ?? p.supplierId) === supplier.id);
  const reversedIds = new Set((payments ?? []).map((p) => p.reverses_payment_id).filter(Boolean));
  const pieces = mine.filter((o) => ARRIVED.includes(o.receipt))
    .reduce((s, o) => s + (o.items ?? []).reduce((a, i) => a + (i.quantityReceived || (o.receipt === "received" ? i.qty : 0)), 0), 0);
  const owes = toMinor(supplier.balance) > 0 && supplier.status === "active";
  const aging = agingQuery.data ?? null;
  const agingRows = aging
    ? [["current", t("pur.agingCurrent", "حالي")], ["d1_30", "1–30"], ["d31_60", "31–60"], ["d61_90", "61–90"], ["d90plus", "+90"], ["noDueDate", t("pur.agingNoDue", "بلا استحقاق")]]
        .filter(([key]) => aging[key].count > 0)
    : [];
  const facts = [
    [t("pur.company", "الشركة"), supplier.company],
    [t("pur.contact", "المسؤول"), supplier.agent],
    [t("pur.phone", "الهاتف"), supplier.phone],
    [t("pur.city", "المدينة"), supplier.city],
    [t("pur.address", "العنوان"), supplier.address],
    [t("pur.taxId", "الرقم الضريبي"), supplier.taxId],
    [t("pur.notes", "ملاحظات"), supplier.notes],
  ].filter(([, v]) => v);

  const tableWrap = "scroll-slim min-h-[160px] flex-1 overflow-auto rounded-lg border border-border bg-surface";
  const th = "h-8 px-2.5 text-[11px] font-semibold";
  const td = "h-10 px-2.5";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={dir} className="flex max-h-[94vh] w-[calc(100vw-1rem)] max-w-5xl flex-col overflow-y-auto scroll-slim lg:overflow-hidden bg-surface-subtle [&>*]:min-w-0">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex flex-wrap items-center gap-2 font-heading text-base">
            {supplier.name}
            <Pill tone={supplier.status === "active" ? RECEIPT_TONE.received : RECEIPT_TONE.cancelled}>
              {supplier.status === "active" ? t("pur.active", "نشط") : t("pur.inactive", "موقوف")}
            </Pill>
            {supplier.paymentTermsDays != null && (
              <span className="num text-[12px] font-normal text-muted-foreground">
                {t("pur.terms", { days: fmtInt(supplier.paymentTermsDays), _fallback: "شروط الدفع: {days} يوم" })}
              </span>
            )}
          </DialogTitle>
          <DialogDescription className="flex flex-wrap gap-x-3 gap-y-1">
            {facts.map(([label, value]) => (
              <span key={label}><span className="text-muted-foreground">{label}: </span><span className="num">{value}</span></span>
            ))}
          </DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex gap-1" role="tablist">
              {[["invoices", t("pur.tabInvoices", "فواتير")], ["returns", t("pur.tabReturns", "مرتجعات")], ["payments", t("pur.tabPayments", "دفعات")]].map(([key, label]) => (
                <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
                  className={`min-h-9 rounded-md border px-3 text-[12px] font-semibold ${tab === key ? "border-primary bg-primary-soft" : "border-border bg-surface"}`}>
                  {label}
                </button>
              ))}
            </div>

            {tab === "invoices" && (mine.length === 0 ? (
              <div className={`${tableWrap} flex items-center justify-center`}>
                <EmptyState icon={Truck} title={t("pur.noInvoices", "لا فواتير توريد مسجلة")} description={t("pur.noInvoicesBody", "سجّل توريدًا جديدًا من صفحة المشتريات ليظهر هنا.")} compact />
              </div>
            ) : (
              <div className={tableWrap}>
                <table className="w-full min-w-[600px] text-sm">
                  <thead className="sticky top-0 bg-muted">
                    <tr className="text-xs text-muted-foreground">
                      <th scope="col" className={`num w-10 text-center ${th}`}>م</th>
                      <th className={`text-start ${th}`}>{t("pur.colNumber", "رقم الفاتورة")}</th>
                      <th className={`text-center ${th}`}>{t("pur.colPieces", "القطع")}</th>
                      <th className={`text-start ${th}`}>{t("pur.colTotal", "الإجمالي")}</th>
                      <th className={`text-start ${th}`}>{t("pur.colBalance", "المستحق")}</th>
                      <th className={`text-center ${th}`}>{t("pur.colDue", "الاستحقاق")}</th>
                      <th className={`text-center ${th}`}>{t("pur.colReceipt", "الاستلام")}</th>
                      <th className={`text-center ${th}`}>{t("pur.colPayment", "الدفع")}</th>
                      <th className={th} />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {mine.map((o, index) => (
                      <tr key={o.id}>
                        <td className={`num text-center text-xs text-muted-foreground ${td}`}>{index + 1}</td>
                        <td className={td}>
                          {onInvoice ? (
                            <button type="button" className="num font-semibold text-primary underline-offset-2 hover:underline" onClick={() => onInvoice(o)}>{o.number}</button>
                          ) : <span className="num font-medium">{o.number}</span>}
                          <span className="num block text-[11px] text-muted-foreground">{fmtDate(o.date)}</span>
                        </td>
                        <td className={`num text-center ${td}`}>{fmtInt(o.pieces)}</td>
                        <td className={`num ${td}`}>{fmtMoney(o.total)}</td>
                        <td className={`num ${td} ${toMinor(o.balance) > 0 ? "font-bold text-primary" : "text-muted-foreground"}`}>{fmtMoney(o.balance)}</td>
                        <td className={`num text-center text-[11px] ${td} ${orderOwes(o) && o.dueDate && todayIso && o.dueDate < todayIso ? "font-bold text-destructive" : "text-muted-foreground"}`}>
                          {o.dueDate ? fmtDate(o.dueDate) : "—"}
                        </td>
                        <td className={`text-center ${td}`}><Pill tone={RECEIPT_TONE[o.receipt]}>{labels.receipt(o.receipt)}</Pill></td>
                        <td className={`text-center ${td}`}>
                          {ARRIVED.includes(o.receipt) ? <Pill tone={PAYMENT_TONE[o.payment]}>{labels.payment(o.payment)}</Pill> : <span className="text-muted-foreground">—</span>}
                        </td>
                        <td className={td}>
                          {orderOwes(o) && supplier.status === "active" && onPay && (
                            <Button variant="outline" className="min-h-8 px-2.5 text-[11px]" disabled={!canPay}
                              title={canPay ? undefined : t("pur.readOnlyPay", "تسجيل الدفعات يتطلب صلاحية دفع الموردين")}
                              onClick={() => onPay(supplier, o)}>{t("pur.payInvoice", "دفع")}</Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}

            {tab === "returns" && (myReturns.length === 0 ? (
              <div className={`${tableWrap} flex items-center justify-center py-8 text-sm text-muted-foreground`}>{t("pur.noReturns", "لا مرتجعات لهذا المورد")}</div>
            ) : (
              <>
                <div className={tableWrap}>
                  <table className="w-full min-w-[560px] text-sm">
                    <thead className="sticky top-0 bg-muted">
                      <tr className="text-xs text-muted-foreground">
                        <th scope="col" className={`num w-10 text-center ${th}`}>م</th>
                        <th className={`text-start ${th}`}>{t("pur.colNumber", "رقم الفاتورة")}</th>
                        <th className={`text-center ${th}`}>{t("pur.colQty", "الكمية")}</th>
                        <th className={`text-start ${th}`}>{t("pur.colTotal", "الإجمالي")}</th>
                        <th className={`text-center ${th}`}>{t("pur.tabReturns", "مرتجعات")}</th>
                        <th className={`text-center ${th}`}>{t("pur.receiptState", "حالة الاستلام")}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {myReturns.map((r, index) => (
                        <tr key={r.id}>
                          <td className={`num text-center text-xs text-muted-foreground ${td}`}>{index + 1}</td>
                          <td className={td}><span className="num font-medium">{r.number}</span><span className="num block text-[11px] text-muted-foreground">{fmtDate(r.date)}</span></td>
                          <td className={`num text-center ${td}`}>{fmtInt(r.qty)}</td>
                          <td className={`num ${td} ${r.status === "accepted" ? "" : "text-muted-foreground"}`}>{fmtMoney(r.amount)}</td>
                          <td className={`text-center text-xs ${td}`}>{labels.settlement(r.settlement)}</td>
                          <td className={`text-center text-xs font-semibold ${td}`}>{labels.returnStatus(r.status)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="text-[11px] text-muted-foreground">{t("pur.returnsNote", "لا يُخصم المرتجع من الحساب إلا عند قبول المورد له.")}</p>
              </>
            ))}

            {tab === "payments" && (myPayments.length === 0 ? (
              <div className={`${tableWrap} flex items-center justify-center py-8 text-sm text-muted-foreground`}>{t("pur.noPayments", "لا دفعات مسجلة بعد")}</div>
            ) : (
              <div className={tableWrap}>
                <table className="w-full min-w-[480px] text-sm">
                  <thead className="sticky top-0 bg-muted">
                    <tr className="text-xs text-muted-foreground">
                      <th className={`text-start ${th}`}>{t("pur.date", "تاريخ التوريد")}</th>
                      <th className={`text-start ${th}`}>{t("pur.method", "طريقة الدفع")}</th>
                      <th className={`text-start ${th}`}>{t("pur.amount", "المبلغ")}</th>
                      <th className={th} />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {myPayments.map((p) => (
                      <tr key={p.id}>
                        <td className={`num ${td}`}>{fmtDate(p.paid_on ?? p.date)}</td>
                        <td className={td}>{methodLabel(t, p.method)}{p.cheque_due_date ? <span className="num block text-[11px] text-muted-foreground">{fmtDate(p.cheque_due_date)}</span> : null}</td>
                        <td className={`num font-semibold ${td}`}>{fmtMoney(p.amount)}</td>
                        <td className={td}>
                          {p.reverses_payment_id ? <Pill>{t("pur.reversalBadge", "دفعة عكسية")}</Pill>
                            : onReversePayment && !reversedIds.has(p.id) ? (
                              <Button variant="ghost" className="h-8 px-2 text-[11px]" disabled={!canPay} onClick={() => onReversePayment(p)}>
                                {t("pur.reversePayment", "عكس الدفعة")}
                              </Button>
                            ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>

          <aside className="scroll-slim flex min-h-0 flex-col gap-2 overflow-y-auto">
            <MoneyBlock big label={owes ? t("pur.balanceAfterReturns", "المستحق بعد المرتجعات") : t("pur.balanceWord", "الرصيد")} value={fmtMoney(supplier.balance)} />
            <div className="grid grid-cols-2 gap-2">
              <MoneyBlock label={t("pur.totalSupplied", "إجمالي التوريدات")} value={fmtMoney(supplier.total)} />
              <MoneyBlock label={t("pur.paid", "المدفوع")} value={fmtMoney(supplier.paid)} tone="text-success" />
            </div>
            <MoneyBlock label={t("pur.creditReturns", "مرتجعات مخصومة")} value={fmtMoneyDeduction(supplier.credit)} />
            {(agingRows.length > 0 || agingQuery.isLoading) && (
              <div className={`${STRIP} space-y-1 px-3 py-2`}>
                <p className="text-[11px] font-bold text-muted-foreground">{t("pur.aging", "أعمار المستحق")}</p>
                {agingQuery.isLoading && <p className="text-[12px] text-muted-foreground">…</p>}
                {agingRows.map(([key, label]) => (
                  <p key={key} className="num flex justify-between text-[12px]">
                    <span>{label} • {fmtInt(aging[key].count)}</span>
                    <span className="font-semibold">{fmtMoney(aging[key].amount)}</span>
                  </p>
                ))}
              </div>
            )}
            <p className="num text-xs text-muted-foreground">
              {t("pur.supplierSummary", { invoices: fmtInt(mine.length), pieces: fmtInt(pieces), returns: fmtInt(myReturns.length), _fallback: "{invoices} فاتورة • {pieces} قطعة مستلمة • {returns} مرتجعًا" })}
            </p>
            {onPay && owes && (
              <Button className="mt-auto min-h-11 font-bold" disabled={!canPay}
                title={canPay ? undefined : t("pur.readOnlyPay", "تسجيل الدفعات يتطلب صلاحية دفع الموردين")}
                onClick={() => onPay(supplier, null)}>{t("pur.payOnAccount", "دفعة على الحساب")}</Button>
            )}
            {!canWrite && !canPay && <p className="text-[11px] font-semibold text-muted-foreground">{t("pur.readOnlyNote", "العرض فقط")}</p>}
          </aside>
        </div>
      </DialogContent>
    </Dialog>
  );
}
