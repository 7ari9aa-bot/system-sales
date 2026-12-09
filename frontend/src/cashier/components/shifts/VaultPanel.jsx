import { useQuery } from "@tanstack/react-query";
import { Landmark } from "lucide-react";
import { posApi } from "@/cashier/api/posApi";
import SectionCard from "@/cashier/components/ui-kit/SectionCard";
import { fmtDateTime, fmtMoney, fmtMoneyDeduction } from "@/cashier/lib/format";
import { useT } from "@/lib/i18n";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const REASON_KEY = { cash_drop: 1, pay_in: 1, pay_out: 1 };

/**
 * The vault, readable: what was handed to it and every manual drawer
 * movement. There is no vault-withdrawal movement in the system, so the
 * headline is «إجمالي المورّد للخزنة» — never a vault balance the data
 * cannot prove.
 */
export default function VaultPanel() {
  const { t } = useT();
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["cashier", "vault-ledger"],
    queryFn: () => posApi.vaultLedger(50, 0),
    staleTime: 30_000,
  });
  const movements = data?.movements ?? [];

  return (
    <SectionCard
      title={t("cashier.vault.title", "الخزنة وحركة النقد اليدوية")}
      description={t("cashier.vault.description", "كل توريد للخزنة وإيداع وصرف سجّله الكاشير، من كل الورديات")}
    >
      {isLoading ? (
        <p role="status" className="text-sm text-muted-foreground">{t("cashier.vault.loading", "جارٍ تحميل حركة الخزنة…")}</p>
      ) : isError ? (
        <div role="alert" className="flex items-center justify-between gap-[3px] text-sm text-rose-700">
          <span>{t("cashier.vault.loadFailed", "تعذّر تحميل حركة الخزنة.")}</span>
          <button type="button" className="font-semibold underline" onClick={() => refetch()}>
            إعادة المحاولة
          </button>
        </div>
      ) : (
        <>
          <div className="grid gap-[3px] sm:grid-cols-3">
            <div className="rounded-xl border border-border p-3">
              <p className="flex items-center gap-[3px] text-xs font-semibold text-muted-foreground">
                <Landmark className="h-4 w-4" /> {t("cashier.vault.droppedTotal", "إجمالي المورّد للخزنة")}
              </p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoney(Number(data?.dropped_total ?? 0))}</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">{t("cashier.vault.droppedHint", "منذ أول وردية — لا يشمل سحبًا من الخزنة (لا يُسجَّل في النظام)")}</p>
            </div>
            <div className="rounded-xl border border-border p-3">
              <p className="text-xs font-semibold text-muted-foreground">{t("cashier.vault.payInTotal", "إجمالي الإيداع بالدرج")}</p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoney(Number(data?.pay_in_total ?? 0))}</p>
            </div>
            <div className="rounded-xl border border-border p-3">
              <p className="text-xs font-semibold text-muted-foreground">{t("cashier.vault.payOutTotal", "إجمالي الصرف من الدرج")}</p>
              <p className="num mt-1 text-lg font-extrabold">{fmtMoneyDeduction(Number(data?.pay_out_total ?? 0))}</p>
            </div>
          </div>
          <div className="mt-3 overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
              <table className="w-full text-sm">
                <thead className="sticky top-0 z-10 bg-card">
                  <tr className="text-xs text-muted-foreground">
                    <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                    <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.vault.colTime", "الوقت")}</th>
                    <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.vault.colMovement", "الحركة")}</th>
                    <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.vault.colNote", "ملاحظة")}</th>
                    <th className="h-8 px-2.5 py-0 text-end font-semibold">{t("cashier.vault.colAmount", "المبلغ")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {movements.map((m, index) => (
                    <tr key={m.id}>
                      <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                      <td className="num h-[34px] px-2.5 py-0 text-xs text-muted-foreground">{fmtDateTime(m.created_at)}</td>
                      <td className="h-[34px] px-2.5 py-0 font-medium">{REASON_KEY[m.reason] ? t(`cashier.vault.reason.${m.reason}`, m.reason) : m.reason}</td>
                      <td className="h-[34px] max-w-60 truncate px-2.5 py-0 text-muted-foreground" title={m.notes ?? ""}>
                        {m.notes || "—"}
                      </td>
                      <td className="num h-[34px] px-2.5 py-0 text-end font-bold">
                        {m.direction === "in" ? fmtMoney(Number(m.amount)) : fmtMoneyDeduction(Number(m.amount))}
                      </td>
                    </tr>
                  ))}
                  <TableFillerRows rowCount={movements.length} columns={4} />
                </tbody>
              </table>
          </div>
          {movements.length === 0 ? (
                <p className="mt-2 text-[11px] text-muted-foreground">
                  {t("cashier.vault.empty", "لا توجد حركات يدوية بعد. توريد الخزنة والإيداع والصرف من شاشة الكاشير ستظهر هنا.")}
                </p>
              ) : null}
              {movements.length >= 50 ? (
                <p className="mt-2 text-[11px] text-muted-foreground">{t("cashier.vault.latestNote", "يُعرض أحدث 50 حركة؛ الإجماليات أعلاه تشمل كل الحركات.")}</p>
              ) : null}
        </>
      )}
    </SectionCard>
  );
}
