import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Printer } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Textarea } from "@/cashier/components/ui/textarea";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import { posApi } from "@/cashier/api/posApi";
import { useShiftSales } from "@/cashier/api/usePosSale";
import { denominationRows } from "@/cashier/api/denominations";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { fmtDateTime, fmtInt, fmtMoney, fmtMoneyDeduction, fmtMoneyOrDash, uiDir } from "@/cashier/lib/format";
import { useT } from "@/lib/i18n";

const METHOD_LABEL = { cash: "النقدية", card: "البطاقة", wallet: "المحفظة", bank_transfer: "التحويل البنكي" };
const REASON_LABEL = {
  pay_in: "إيداع بالدرج",
  pay_out: "صرف من الدرج",
  cash_drop: "توريد للخزنة",
  vault_withdrawal: "سحب من الخزنة",
  bank_deposit: "توريد للبنك",
  movement_reversal: "عكس حركة",
  shift_reopen: "إعادة فتح الوردية",
  shift_force_close: "إغلاق قسري",
  float_adjust: "تعديل عهدة",
};

function Row({ label, value, strong, tone }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-border/60 py-1.5 text-[13px] last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className={`num ${strong ? "font-bold" : "font-medium"} ${tone ?? ""}`}>{value}</span>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <section className="rounded-xl border border-border bg-[hsl(var(--surface))] p-3">
      <h3 className="mb-1.5 text-xs font-bold">{title}</h3>
      {children}
    </section>
  );
}

function Denominations({ stored }) {
  const rows = denominationRows(stored);
  if (!rows.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-1.5">
      {rows.map((r) => (
        <span key={r.face} className="num rounded-md border border-border bg-card px-1.5 py-0.5 text-[11px]">
          <bdi>{r.face}</bdi> × {fmtInt(r.pieces)} = {fmtMoney(r.totalMinor / 100)}
        </span>
      ))}
    </div>
  );
}

/**
 * ملف الوردية / تقرير X-Z: كل ما يخص الوردية في مكان واحد — المبيعات
 * والمرتجعات والاستبدال والإلغاء، تسوية وسائل الدفع، عدّ الدرج والفرق
 * واعتماده، توزيع الإغلاق، الحركات اليدوية والتدقيق، التسليمات،
 * والفواتير. الطباعة والتصدير من نفس البيانات.
 */
export default function ShiftProfile({ open, onOpenChange, shift, employees = {}, onChanged }) {
  const t = useT();
  const qc = useQueryClient();
  const [action, setAction] = useState(null); // "reopen" | "force" | {reverse: movement}
  const [reason, setReason] = useState("");
  const report = useQuery({
    queryKey: ["cashier", "shift-report", shift?.id],
    queryFn: () => posApi.report(shift.id),
    enabled: Boolean(open && shift?.id),
    staleTime: 0,
    gcTime: 0,
  });
  const sales = useShiftSales(open ? shift?.id : "");
  const mutate = useMutation({
    mutationFn: async () => {
      if (action === "reopen") return posApi.reopenSession(shift.id, reason);
      if (action === "force") return posApi.forceCloseSession(shift.id, { reason: reason.trim() });
      return posApi.reverseCashMovement(action.reverse.id, reason);
    },
    onSuccess: () => {
      toast.success(
        action === "reopen"
          ? t("cashier.shifts.reopenDone")
          : action === "force"
            ? t("cashier.shifts.forceCloseDone")
            : t("cashier.vault.reverseDone"),
      );
      setAction(null);
      setReason("");
      qc.invalidateQueries({ queryKey: ["cashier", "shifts"] });
      qc.invalidateQueries({ queryKey: ["cashier", "vault-ledger"] });
      report.refetch();
      onChanged?.();
    },
    onError: (err) => toast.error(err?.message || "تعذّر تنفيذ العملية."),
  });
  if (!shift) return null;
  const r = report.data;
  const nameOf = (id) => (id ? employees[id] ?? "موظف" : "—");
  const drawer = r?.drawer ?? {};
  const variance = drawer.variance == null ? null : Number(drawer.variance);

  function exportProfileCsv() {
    if (!r) return;
    const rows = [
      ["opening", r.opening_balance],
      ["sales", r.sales?.total],
      ["discounts", r.sales?.discounts_total],
      ["tax", r.sales?.taxes_total],
      ["returns", r.returns?.total],
      ["exchange_difference", r.exchanges?.difference_total],
      ["net_sales", r.net_sales],
      ["closing_balance_book", r.closing_balance],
      ["drawer_expected", drawer.expected_cash],
      ["drawer_counted", drawer.counted_cash],
      ["variance", drawer.variance],
      ["next_float", drawer.next_float],
      ["deposit", drawer.deposit_amount],
      ["deposit_destination", drawer.deposit_destination],
      ...Object.entries(r.by_method ?? {}).map(([m, v]) => [`method_${m}`, v]),
      ...(r.movements ?? []).map((m) => [
        `movement_${m.reason}`,
        `${m.direction === "in" ? "+" : "-"}${m.amount} ${m.notes ?? ""}`.trim(),
      ]),
    ].map(([item, value]) => ({ item, value: value ?? "" }));
    exportCsv(`shift-${shift.id}.csv`, [
      { key: "item", header: "البند" },
      { key: "value", header: "القيمة" },
    ], rows);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir={uiDir()} className="max-h-[92vh] max-w-3xl overflow-y-auto scroll-slim [&::-webkit-scrollbar]:w-1.5">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">
            {r ? (r.report_kind === "Z" ? t("cashier.shifts.zReport") : t("cashier.shifts.xReport")) : t("cashier.shifts.profile")}
            {" — "}{shift.number}
          </DialogTitle>
          <DialogDescription>
            {shift.employee}
            {shift.registerName ? ` • ${shift.registerName}` : ""} • فتح {fmtDateTime(shift.date)}
            {shift.closedAt ? ` • إغلاق ${fmtDateTime(shift.closedAt)}` : " • ما زالت مفتوحة"}
          </DialogDescription>
        </DialogHeader>

        <Link
          to={`/cashier/activity-log?group=drawer${shift.employeeId ? `&actor=${encodeURIComponent(shift.employeeId)}` : ""}`}
          className="text-[12.5px] font-semibold text-primary hover:underline print:hidden"
        >
          عمليات الدرج والورديات في سجل العمليات
        </Link>

        <div className="flex flex-wrap items-center gap-2 print:hidden">
          <StatusBadge kind="shift" value={shift.status} />
          {r?.session?.force_closed ? (
            <span className="rounded-md bg-destructive/10 px-2 py-0.5 text-[11px] font-bold text-destructive">
              {t("cashier.shifts.forceClosedBadge")}
            </span>
          ) : null}
          {r?.session?.reopen_count ? (
            <span className="rounded-md bg-warning/10 px-2 py-0.5 text-[11px] font-bold text-warning">
              {t("cashier.shifts.reopenedBadge", { n: r.session.reopen_count })}
            </span>
          ) : null}
          <span className="ms-auto flex gap-2">
            <Button variant="outline" size="sm" onClick={exportProfileCsv} disabled={!r}>
              <Download className="h-3.5 w-3.5" /> CSV
            </Button>
            <Button variant="outline" size="sm" onClick={() => window.print()} disabled={!r}>
              <Printer className="h-3.5 w-3.5" /> {t("cashier.shifts.print")}
            </Button>
            {shift.status === "closed" ? (
              <Button variant="outline" size="sm" onClick={() => setAction("reopen")}>
                {t("cashier.shifts.reopen")}
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => setAction("force")}>
                {t("cashier.shifts.forceClose")}
              </Button>
            )}
          </span>
        </div>

        {action ? (
          <div className="grid gap-2 rounded-xl border border-warning/40 bg-warning/10 p-3 print:hidden">
            <label className="text-xs font-semibold" htmlFor="shift-action-reason">
              {t("cashier.shifts.reasonRequired")}
            </label>
            <Textarea
              id="shift-action-reason"
              rows={2}
              maxLength={500}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <div className="flex gap-2">
              <Button size="sm" disabled={!reason.trim() || mutate.isPending} onClick={() => mutate.mutate()}>
                {mutate.isPending ? "جارٍ التنفيذ…" : "تأكيد"}
              </Button>
              <Button size="sm" variant="outline" onClick={() => { setAction(null); setReason(""); }}>
                إلغاء
              </Button>
            </div>
          </div>
        ) : null}

        {report.isLoading ? (
          <p role="status" className="p-4 text-center text-sm text-muted-foreground">جارٍ تحميل ملف الوردية…</p>
        ) : report.isError ? (
          <div role="alert" className="flex items-center justify-between rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
            <span>{t("cashier.shifts.profileLoadFailed")}</span>
            <Button variant="outline" size="sm" onClick={() => report.refetch()}>إعادة المحاولة</Button>
          </div>
        ) : r ? (
          <div className="print-area grid gap-3">
            {r.blind ? (
              <p className="rounded-md bg-warning/10 px-3 py-2 text-xs font-semibold text-warning">
                {t("cashier.shifts.blindNote")}
              </p>
            ) : null}
            <div className="grid gap-3 md:grid-cols-2">
              <Section title="حركة اليوم">
                <Row label="رصيد بداية اليوم" value={fmtMoneyOrDash(r.opening_balance)} />
                <Denominations stored={r.opening_denominations} />
                {r.opening_discrepancy != null && Number(r.opening_discrepancy) !== 0 ? (
                  <Row
                    label={t("cashier.shifts.openingDiscrepancy")}
                    value={fmtMoney(Number(r.opening_discrepancy))}
                    tone="text-destructive"
                  />
                ) : null}
                <Row label={`إجمالي المبيعات (${r.sales.invoice_count == null ? "—" : fmtInt(r.sales.invoice_count)} فاتورة • ${r.sales.pieces == null ? "—" : fmtInt(r.sales.pieces)} قطعة)`} value={fmtMoneyOrDash(r.sales.total)} strong />
                <Row label={t("cashier.shifts.discounts")} value={fmtMoneyOrDash(r.sales.discounts_total)} />
                <Row label={t("cashier.shifts.tax")} value={fmtMoneyOrDash(r.sales.taxes_total)} />
                <Row label={`المرتجعات (${r.returns.return_count == null ? "—" : fmtInt(r.returns.return_count)})`} value={r.returns.total == null ? "—" : fmtMoneyDeduction(r.returns.total)} tone="text-destructive" />
                <Row label={`فرق الاستبدال (${r.exchanges.exchange_count == null ? "—" : fmtInt(r.exchanges.exchange_count)})`} value={fmtMoneyOrDash(r.exchanges.difference_total)} />
                <Row label={t("cashier.shifts.voids")} value={r.voids.void_count == null ? "—" : fmtInt(r.voids.void_count)} />
                <Row label="صافي المبيعات" value={fmtMoneyOrDash(r.net_sales)} strong />
                <Row label="الرصيد الدفتري لنهاية اليوم" value={fmtMoneyOrDash(r.closing_balance)} strong />
              </Section>

              <Section title="الدرج والعهدة">
                <Row label={t("cashier.shifts.expected")} value={fmtMoneyOrDash(drawer.expected_cash)} />
                <Row
                  label={t("cashier.shifts.counted")}
                  value={drawer.counted_cash == null ? t("cashier.shifts.notCounted") : fmtMoney(drawer.counted_cash)}
                  strong
                />
                <Denominations stored={drawer.closing_denominations} />
                {variance !== null ? (
                  <Row
                    label={t("cashier.shifts.variance")}
                    value={variance === 0 ? "مطابق" : `${variance < 0 ? "عجز" : "زيادة"} ${fmtMoney(Math.abs(variance))}`}
                    tone={variance === 0 ? "text-success" : "text-destructive"}
                    strong
                  />
                ) : null}
                {drawer.variance_reason ? <Row label={t("cashier.shifts.varianceReason")} value={drawer.variance_reason} /> : null}
                {drawer.variance_approved_by_user_id ? (
                  <Row label={t("cashier.shifts.approvedBy")} value={nameOf(drawer.variance_approved_by_user_id)} />
                ) : null}
                {drawer.next_float != null ? (
                  <>
                    <Row label={t("cashier.shifts.nextFloat")} value={fmtMoney(drawer.next_float)} />
                    <Row
                      label={`${t("cashier.shifts.deposit")} (${t(`cashier.shifts.dest.${drawer.deposit_destination ?? "safe"}`, drawer.deposit_destination ?? "")})`}
                      value={fmtMoneyOrDash(drawer.deposit_amount)}
                    />
                  </>
                ) : null}
                {r.session.force_close_reason ? (
                  <Row label={t("cashier.shifts.forceClose")} value={r.session.force_close_reason} tone="text-destructive" />
                ) : null}
              </Section>
            </div>

            {(r.reconciliations?.length || Object.keys(r.by_method ?? {}).length) ? (
              <Section title={t("cashier.shifts.methods")}>
                {r.reconciliations?.length
                  ? r.reconciliations.map((m) => (
                      <Row
                        key={m.method}
                        label={`${METHOD_LABEL[m.method] ?? m.method} — متوقع ${fmtMoney(m.expected_amount)} • معدود ${fmtMoney(m.counted_amount)}`}
                        value={Number(m.variance) === 0 ? "مطابق" : fmtMoney(Number(m.variance))}
                        tone={Number(m.variance) === 0 ? "text-success" : "text-destructive"}
                      />
                    ))
                  : Object.entries(r.by_method).map(([m, v]) => (
                      <Row key={m} label={METHOD_LABEL[m] ?? m} value={fmtMoneyOrDash(v)} />
                    ))}
              </Section>
            ) : null}

            {r.handovers?.length ? (
              <Section title={t("cashier.shifts.handovers")}>
                {r.handovers.map((h) => (
                  <div key={h.id} className="border-b border-border/60 py-1.5 text-[13px] last:border-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span>{nameOf(h.from_user_id)} ← {nameOf(h.to_user_id)} • {fmtDateTime(h.created_at)}</span>
                      <span className="num font-medium">
                        معدود {fmtMoney(h.counted_cash)}
                        {h.variance != null && Number(h.variance) !== 0
                          ? ` • فرق ${fmtMoney(Number(h.variance))}`
                          : ""}
                      </span>
                    </div>
                    {h.note ? <p className="text-xs text-muted-foreground">{h.note}</p> : null}
                    <Denominations stored={h.denominations} />
                  </div>
                ))}
              </Section>
            ) : null}

            <Section title={t("cashier.shifts.movements")}>
              {r.movements?.length ? (
                <div className="max-h-56 overflow-y-auto scroll-slim [&::-webkit-scrollbar]:w-1.5">
                  {r.movements.map((m) => (
                    <div key={m.id} className="flex flex-wrap items-center gap-2 border-b border-border/60 py-1.5 text-[13px] last:border-0">
                      <span className="num text-xs text-muted-foreground">{fmtDateTime(m.created_at)}</span>
                      <span className="font-medium">{REASON_LABEL[m.reason] ?? m.reason}</span>
                      {m.category ? (
                        <span className="rounded bg-muted px-1.5 py-0.5 text-[11px]">
                          {t(`cashier.vault.category.${m.category}`, m.category)}
                        </span>
                      ) : null}
                      <span className="min-w-0 flex-1 truncate text-muted-foreground" title={m.notes ?? ""}>
                        {m.notes || "—"} • {nameOf(m.created_by_user_id)}
                      </span>
                      {m.reversed ? (
                        <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-semibold">{t("cashier.vault.reversed")}</span>
                      ) : null}
                      <span className="num font-bold">
                        {Number(m.amount) === 0
                          ? "—"
                          : m.direction === "in"
                            ? fmtMoney(m.amount)
                            : fmtMoneyDeduction(m.amount)}
                      </span>
                      {shift.status === "open" && !m.reversed && ["pay_in", "pay_out", "cash_drop", "vault_withdrawal"].includes(m.reason) && !m.reference_type ? (
                        <Button
                          variant="outline"
                          size="sm"
                          className="h-6 px-2 text-[11px] print:hidden"
                          onClick={() => setAction({ reverse: m })}
                        >
                          {t("cashier.vault.reverse")}
                        </Button>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[13px] text-muted-foreground">لا حركات يدوية في هذه الوردية.</p>
              )}
            </Section>

            <Section title="فواتير اليوم">
              <div className="max-h-56 overflow-y-auto scroll-slim [&::-webkit-scrollbar]:w-1.5">
                {sales.isLoading ? (
                  <p role="status" className="p-3 text-center text-sm text-muted-foreground">جارٍ تحميل الفواتير…</p>
                ) : sales.isError ? (
                  <p role="alert" className="p-3 text-center text-sm text-destructive">تعذّر تحميل الفواتير.</p>
                ) : (sales.data ?? []).length === 0 ? (
                  <p className="p-3 text-center text-sm text-muted-foreground">لا توجد فواتير في هذا اليوم.</p>
                ) : (
                  sales.data.map((inv) => (
                    <Link
                      key={inv.id}
                      to={`/cashier/sales/${inv.id}?shift=${encodeURIComponent(shift.id)}`}
                      className="flex items-center justify-between gap-2 border-b border-border/60 px-1 py-1.5 text-[13px] last:border-0 hover:bg-muted/50"
                    >
                      <span className="num font-bold text-primary">{inv.number}</span>
                      <span className="num text-xs text-muted-foreground">{fmtDateTime(inv.date)}</span>
                      <span className="num text-xs text-muted-foreground">{fmtInt(inv.pieces)} قطعة</span>
                      <span className="num font-bold">{fmtMoney(inv.total)}</span>
                    </Link>
                  ))
                )}
              </div>
              {(r.returns.documents?.length || r.exchanges.documents?.length) ? (
                <p className="num mt-2 text-xs text-muted-foreground">
                  مرتجعات: {r.returns.documents.map((d) => d.receipt_number).join("، ") || "—"}
                  {" • "}استبدال: {r.exchanges.documents.map((d) => d.receipt_number).join("، ") || "—"}
                </p>
              ) : null}
            </Section>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
