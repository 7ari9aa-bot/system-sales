import { useQuery } from "@tanstack/react-query";
import { Landmark } from "lucide-react";
import { posApi } from "@/cashier/api/posApi";
import SectionCard from "@/cashier/components/ui-kit/SectionCard";
import { fmtDateTime, fmtMoney, fmtMoneyDeduction } from "@/cashier/lib/format";

const REASON_LABEL = {
  cash_drop: "توريد للخزنة",
  pay_in: "إيداع بالدرج",
  pay_out: "صرف من الدرج",
};

/**
 * The vault, readable: what was handed to it and every manual drawer
 * movement. There is no vault-withdrawal movement in the system, so the
 * headline is «إجمالي المورّد للخزنة» — never a vault balance the data
 * cannot prove.
 */
export default function VaultPanel() {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["cashier", "vault-ledger"],
    queryFn: () => posApi.vaultLedger(50, 0),
    staleTime: 30_000,
  });
  const movements = data?.movements ?? [];

  return (
    <SectionCard
      title="الخزنة وحركة النقد اليدوية"
      description="كل توريد للخزنة وإيداع وصرف سجّله الكاشير، من كل الورديات"
    >
      {isLoading ? (
        <p role="status" className="text-sm text-muted-foreground">جارٍ تحميل حركة الخزنة…</p>
      ) : isError ? (
        <div role="alert" className="flex items-center justify-between gap-3 text-sm text-rose-700">
          <span>تعذّر تحميل حركة الخزنة.</span>
          <button type="button" className="font-semibold underline" onClick={() => refetch()}>
            إعادة المحاولة
          </button>
        </div>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-border p-3">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-muted-foreground">
                <Landmark className="h-4 w-4" /> إجمالي المورّد للخزنة
              </p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoney(Number(data?.dropped_total ?? 0))}</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">منذ أول وردية — لا يشمل سحبًا من الخزنة (لا يُسجَّل في النظام)</p>
            </div>
            <div className="rounded-xl border border-border p-3">
              <p className="text-xs font-semibold text-muted-foreground">إجمالي الإيداع بالدرج</p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoney(Number(data?.pay_in_total ?? 0))}</p>
            </div>
            <div className="rounded-xl border border-border p-3">
              <p className="text-xs font-semibold text-muted-foreground">إجمالي الصرف من الدرج</p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoneyDeduction(Number(data?.pay_out_total ?? 0))}</p>
            </div>
          </div>
          {movements.length === 0 ? (
            <p className="mt-3 text-sm text-muted-foreground">
              لا توجد حركات يدوية بعد. توريد الخزنة والإيداع والصرف من شاشة الكاشير ستظهر هنا.
            </p>
          ) : (
            <div className="mt-3 overflow-x-auto scroll-slim">
              <table className="w-full min-w-[520px] text-sm">
                <thead>
                  <tr className="text-xs text-muted-foreground">
                    <th className="px-2 py-1.5 text-start font-semibold">الوقت</th>
                    <th className="px-2 py-1.5 text-start font-semibold">الحركة</th>
                    <th className="px-2 py-1.5 text-start font-semibold">ملاحظة</th>
                    <th className="px-2 py-1.5 text-end font-semibold">المبلغ</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {movements.map((m) => (
                    <tr key={m.id}>
                      <td className="num px-2 py-2 text-xs text-muted-foreground">{fmtDateTime(m.created_at)}</td>
                      <td className="px-2 py-2 font-medium">{REASON_LABEL[m.reason] ?? m.reason}</td>
                      <td className="max-w-[240px] truncate px-2 py-2 text-muted-foreground" title={m.notes ?? ""}>
                        {m.notes || "—"}
                      </td>
                      <td className="num px-2 py-2 text-end font-bold">
                        {m.direction === "in" ? fmtMoney(Number(m.amount)) : fmtMoneyDeduction(Number(m.amount))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {movements.length >= 50 ? (
                <p className="mt-2 text-[11px] text-muted-foreground">يُعرض أحدث 50 حركة؛ الإجماليات أعلاه تشمل كل الحركات.</p>
              ) : null}
            </div>
          )}
        </>
      )}
    </SectionCard>
  );
}
