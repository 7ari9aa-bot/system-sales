import { Truck } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import { toMinor } from "@/cashier/api/money";
import { PAYMENT_LABEL, RECEIPT_LABEL, RETURN_STATUS_LABEL, SETTLEMENT_LABEL } from "@/cashier/api/purchasingAdapter";
import { fmtDate, fmtInt, fmtMoney, fmtMoneyDeduction } from "@/cashier/lib/format";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const TONE = { unpaid: "text-amber-600", partial: "text-sky-700", paid: "text-emerald-700" };

// سجل تعاملات مورد واحد. الأرقام الأربعة الكبيرة جاية من حساب الخادم نفسه (من الفواتير والمدفوعات والمرتجعات)،
// مش بتتجمّع هنا من الفواتير: دفعة على الحساب أو مرتجع بدون فاتورة مش هيطلع في مجموع الفواتير.
export default function SupplierHistoryDialog({ open, onOpenChange, supplier, orders = [], returns = [], onPay, canWrite = true }) {
  if (!supplier) return null;
  const mine = orders.filter((o) => o.supplierId === supplier.id && o.receipt !== "cancelled");
  const myReturns = returns.filter((r) => r.supplierId === supplier.id);
  const pieces = mine.filter((o) => o.receipt === "received").reduce((s, o) => s + o.pieces, 0);
  const owes = toMinor(supplier.balance) > 0;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-h-[92vh] max-w-2xl overflow-y-auto scroll-slim">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">سجل تعاملات {supplier.name}</DialogTitle>
          <DialogDescription className="flex flex-wrap items-center gap-[3px]">
            <span>{supplier.company}</span>
            <span className="num">{supplier.phone}</span>
            <span>{supplier.agent}</span>
          </DialogDescription>
        </DialogHeader>

        {mine.length === 0 && myReturns.length === 0 && (
          <EmptyState icon={Truck} title="لا توجد فواتير توريد مسجلة" description="سجّل توريدًا جديدًا من صفحة المشتريات ليظهر هنا." compact />
        )}
          <>
              <>
                <p className="text-xs font-bold text-muted-foreground">فواتير التوريد</p>
                <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
                  <table className="w-full min-w-[560px] text-sm">
                    <thead className="sticky top-0 bg-muted/70 backdrop-blur">
                      <tr className="text-xs text-muted-foreground">
                        <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">الفاتورة</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">التاريخ</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">القطع</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">الإجمالي</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">المتبقي</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">الاستلام</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">الدفع</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {mine.map((o, index) => (
                        <tr key={o.id}>
                          <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                          <td className="num h-[34px] px-2.5 py-0 font-medium">{o.number}</td>
                          <td className="num h-[34px] px-2.5 py-0 text-xs text-muted-foreground">{fmtDate(o.date)}</td>
                          <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(o.pieces)}</td>
                          <td className="num h-[34px] px-2.5 py-0">{fmtMoney(o.total)}</td>
                          <td className={toMinor(o.balance) > 0 ? "num h-[34px] px-2.5 py-0 font-bold text-amber-600" : "num h-[34px] px-2.5 py-0 text-muted-foreground"}>{fmtMoney(o.balance)}</td>
                          <td className="h-[34px] px-2.5 py-0 text-center text-xs">{RECEIPT_LABEL[o.receipt]}</td>
                          <td className={`h-[34px] px-2.5 py-0 text-center text-xs font-semibold ${TONE[o.payment] ?? ""}`}>
                            {o.receipt === "received" ? PAYMENT_LABEL[o.payment] : "—"}
                            {o.receipt === "received" && toMinor(o.balance) > 0 && onPay && (
                              <Button variant="outline" className="ms-2 min-h-9 px-2.5 text-[11px]" disabled={!canWrite} title={canWrite ? undefined : "سداد المورد يتطلب صلاحية «inventory:write» من صاحب المحل."} onClick={() => onPay(supplier, o)}>دفع</Button>
                            )}
                          </td>
                        </tr>
                      ))}
                      <TableFillerRows rowCount={mine.length} columns={7} />
                    </tbody>
                  </table>
                </div>
              </>

              <>
                <p className="text-xs font-bold text-muted-foreground">مرتجعات للمورد</p>
                <div className="overflow-auto scroll-slim rounded-none border border-border" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
                  <table className="w-full min-w-[560px] text-sm">
                    <thead className="sticky top-0 bg-muted/70 backdrop-blur">
                      <tr className="text-xs text-muted-foreground">
                        <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">المرتجع</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">التاريخ</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية</th>
                        <th className="h-8 px-2.5 py-0 text-start font-semibold">القيمة</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">التسوية</th>
                        <th className="h-8 px-2.5 py-0 text-center font-semibold">الحالة</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {myReturns.map((r, index) => (
                        <tr key={r.id}>
                          <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                          <td className="num h-[34px] px-2.5 py-0 font-medium">{r.number}</td>
                          <td className="num h-[34px] px-2.5 py-0 text-xs text-muted-foreground">{fmtDate(r.date)}</td>
                          <td className="num h-[34px] px-2.5 py-0 text-center">{fmtInt(r.qty)}</td>
                          <td className={r.status === "accepted" ? "num h-[34px] px-2.5 py-0" : "num h-[34px] px-2.5 py-0 text-muted-foreground"}>{fmtMoney(r.amount)}</td>
                          <td className="h-[34px] px-2.5 py-0 text-center text-xs">{SETTLEMENT_LABEL[r.settlement]}</td>
                          <td className="h-[34px] px-2.5 py-0 text-center text-xs font-semibold">{RETURN_STATUS_LABEL[r.status]}</td>
                        </tr>
                      ))}
                      <TableFillerRows rowCount={myReturns.length} columns={6} />
                    </tbody>
                  </table>
                </div>
                <p className="text-[11px] text-muted-foreground">لا يُخصم المرتجع من الحساب إلا عند قبول المورد له.</p>
              </>
          </>

        <div className="grid gap-[3px] sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg bg-muted/50 px-3 py-2">
            <p className="text-[11px] text-muted-foreground">إجمالي التوريدات</p>
            <p className="num font-heading text-base font-bold">{fmtMoney(supplier.total)}</p>
          </div>
          <div className="rounded-lg bg-emerald-50 px-3 py-2">
            <p className="text-[11px] text-emerald-800">المدفوع</p>
            <p className="num font-heading text-base font-bold text-emerald-700">{fmtMoney(supplier.paid)}</p>
          </div>
          <div className="rounded-lg bg-sky-50 px-3 py-2">
            <p className="text-[11px] text-sky-800">مرتجعات مخصومة</p>
            <p className="num font-heading text-base font-bold text-sky-700">{fmtMoneyDeduction(supplier.credit)}</p>
          </div>
          <div className="rounded-lg bg-amber-50 px-3 py-2">
            <p className="text-[11px] text-amber-800">{owes ? "المستحق بعد المرتجعات" : "الرصيد"}</p>
            <p className="num font-heading text-base font-bold text-amber-700">{fmtMoney(supplier.balance)}</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-[3px]">
          <p className="num text-xs text-muted-foreground">
            {fmtInt(mine.length)} فاتورة • {fmtInt(pieces)} قطعة مستلمة • {fmtInt(myReturns.length)} مرتجعًا
          </p>
          {onPay && owes && <Button className="min-h-10 font-bold" disabled={!canWrite} title={canWrite ? undefined : "سداد المورد يتطلب صلاحية «inventory:write» من صاحب المحل."} onClick={() => onPay(supplier, null)}>تسجيل دفعة على الحساب</Button>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
