import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Landmark } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/cashier/components/ui/select";
import { Textarea } from "@/cashier/components/ui/textarea";
import { posApi } from "@/cashier/api/posApi";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { fmtDateTime, fmtInt, fmtMoney, fmtMoneyDeduction } from "@/cashier/lib/format";
import { useT } from "@/lib/i18n";

const PAGE = 30;
const REASONS = ["cash_drop", "pay_in", "pay_out", "vault_withdrawal", "bank_deposit", "movement_reversal"];

/**
 * الخزنة: رصيد حقيقي (توريدات + إيداعات إغلاق − سحوبات − توريدات بنكية)
 * وسجلّ قابل للتصفية والتصدير. بطاقة مضغوطة بمقاس مهمتها: الرصيد عنوان،
 * والسجل يتمرر داخليًا بشريط رفيع، والحالة الفارغة سطر واحد.
 */
export default function VaultPanel({ employees = {}, openShiftId = null }) {
  const t = useT();
  const qc = useQueryClient();
  const [reason, setReason] = useState("all");
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [action, setAction] = useState(null);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");

  const vault = useQuery({
    queryKey: ["cashier", "vault-ledger", reason, search, limit],
    queryFn: () =>
      posApi.vaultLedger(limit, 0, { reason: reason === "all" ? "" : reason, q: search.trim() }),
    staleTime: 0,
    gcTime: 0,
  });
  const data = vault.data;
  const rows = data?.movements ?? [];
  const totalCount = data?.total_count ?? rows.length;

  const mutate = useMutation({
    mutationFn: async () =>
      action === "bank"
        ? posApi.addCashMovement(
            openShiftId,
            { reason: "bank_deposit", amount, notes: note },
            { intent: crypto.randomUUID() },
          )
        : posApi.reverseCashMovement(action.reverse.id, note),
    onSuccess: () => {
      toast.success(action === "bank" ? t("cashier.vault.bankDeposit") : t("cashier.vault.reverseDone"));
      setAction(null);
      setAmount("");
      setNote("");
      qc.invalidateQueries({ queryKey: ["cashier", "vault-ledger"] });
      qc.invalidateQueries({ queryKey: ["cashier", "shifts"] });
    },
    onError: (err) => toast.error(err?.message || "تعذّر تنفيذ العملية."),
  });

  function exportRows() {
    exportCsv("vault-ledger.csv", [
      { key: "created_at", header: t("cashier.vault.colTime") },
      { header: t("cashier.vault.colMovement"), value: (m) => t(`cashier.vault.reason.${m.reason}`, m.reason) },
      { header: t("cashier.vault.colAmount"), value: (m) => `${m.direction === "in" ? "" : "-"}${m.amount}` },
      { key: "category", header: t("pos.cashMovement.category") },
      { header: t("cashier.vault.colActor"), value: (m) => employees[m.created_by_user_id] ?? "" },
      { key: "notes", header: t("cashier.vault.colNote") },
    ], rows);
  }

  return (
    <section
      aria-label={t("cashier.vault.title")}
      className="flex min-h-0 flex-col rounded-2xl border border-border bg-[hsl(var(--surface))] p-3"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="font-heading text-sm font-bold">{t("cashier.vault.title")}</h2>
          <p className="text-[11px] text-muted-foreground">{t("cashier.vault.balanceHint")}</p>
        </div>
        <div className="flex gap-1.5">
          <Button variant="outline" size="sm" className="h-7 px-2 text-[11px]" onClick={exportRows} disabled={!rows.length}>
            <Download className="h-3.5 w-3.5" /> {t("cashier.vault.export")}
          </Button>
          <Button
            variant="outline"
            size="sm"
            className="h-7 px-2 text-[11px]"
            disabled={!openShiftId}
            title={openShiftId ? t("cashier.vault.bankDepositHint") : t("cashier.shifts.noOpenDrawer")}
            onClick={() => setAction("bank")}
          >
            <Landmark className="h-3.5 w-3.5" /> {t("cashier.vault.bankDeposit")}
          </Button>
        </div>
      </div>

      <div className="mt-2 grid grid-cols-2 gap-1.5 text-center">
        <div className="col-span-2 rounded-xl bg-card px-3 py-2">
          <div className="text-[11px] font-semibold text-muted-foreground">{t("cashier.vault.balance")}</div>
          <div className="num text-xl font-bold" data-testid="vault-balance">
            {data ? fmtMoney(data.vault_balance) : "—"}
          </div>
        </div>
        {[
          [t("cashier.vault.droppedTotal"), data?.dropped_total],
          [t("cashier.vault.withdrawnTotal"), data?.withdrawn_total],
          [t("cashier.vault.bankTotal"), data?.bank_deposited_total],
          [t("cashier.vault.payOutTotal"), data?.paid_out_total],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg bg-card/70 px-2 py-1.5">
            <div className="truncate text-[10px] text-muted-foreground" title={label}>{label}</div>
            <div className="num text-[13px] font-bold">{value == null ? "—" : fmtMoney(value)}</div>
          </div>
        ))}
      </div>

      <div className="mt-2 flex gap-1.5">
        <Select value={reason} onValueChange={(v) => { setReason(v); setLimit(PAGE); }}>
          <SelectTrigger className="h-8 w-36 text-xs" aria-label={t("cashier.vault.colMovement")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">{t("cashier.vault.allReasons")}</SelectItem>
            {REASONS.map((r) => (
              <SelectItem key={r} value={r}>{t(`cashier.vault.reason.${r}`, r)}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Input
          className="h-8 flex-1 text-xs"
          value={search}
          onChange={(e) => { setSearch(e.target.value); setLimit(PAGE); }}
          placeholder={t("cashier.vault.search")}
          aria-label={t("cashier.vault.search")}
        />
      </div>

      {action ? (
        <div className="mt-2 grid gap-2 rounded-xl border border-warning/40 bg-warning/10 p-2.5">
          <p className="text-xs font-semibold">
            {action === "bank" ? t("cashier.vault.bankDepositHint") : t("cashier.vault.reverseTitle")}
          </p>
          {action === "bank" ? (
            <Input
              inputMode="decimal"
              dir="ltr"
              className="num h-8"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder={t("cashier.vault.amount")}
              aria-label={t("cashier.vault.amount")}
            />
          ) : null}
          <Textarea
            rows={2}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={action === "bank" ? t("cashier.vault.colNote") : t("cashier.vault.reverseReason")}
            aria-label={action === "bank" ? t("cashier.vault.colNote") : t("cashier.vault.reverseReason")}
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={mutate.isPending || (action === "bank" ? !amount : !note.trim())}
              onClick={() => mutate.mutate()}
            >
              {mutate.isPending ? "جارٍ التنفيذ…" : "تأكيد"}
            </Button>
            <Button size="sm" variant="outline" onClick={() => { setAction(null); setNote(""); setAmount(""); }}>
              إلغاء
            </Button>
          </div>
        </div>
      ) : null}

      <div className="mt-2 min-h-0 flex-1 overflow-y-auto scroll-slim [&::-webkit-scrollbar]:w-1.5" data-testid="vault-scroll">
        {vault.isLoading ? (
          <p role="status" className="p-3 text-center text-xs text-muted-foreground">{t("cashier.vault.loading")}</p>
        ) : vault.isError ? (
          <div role="alert" className="flex items-center justify-between rounded-md border border-destructive/30 bg-destructive/10 p-2.5 text-xs text-destructive">
            <span>{t("cashier.vault.loadFailed")}</span>
            <Button variant="outline" size="sm" onClick={() => vault.refetch()}>إعادة المحاولة</Button>
          </div>
        ) : rows.length === 0 ? (
          <p className="p-3 text-center text-xs text-muted-foreground">{t("cashier.vault.empty")}</p>
        ) : (
          rows.map((m) => (
            <div key={m.id} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 border-b border-border/60 py-1.5 text-xs last:border-0">
              <span className="num text-[11px] text-muted-foreground">{fmtDateTime(m.created_at)}</span>
              <span className="font-semibold">{t(`cashier.vault.reason.${m.reason}`, m.reason)}</span>
              {m.category ? (
                <span className="rounded bg-muted px-1 py-0.5 text-[10px]">{t(`cashier.vault.category.${m.category}`, m.category)}</span>
              ) : null}
              {m.reversed ? (
                <span className="rounded bg-muted px-1 py-0.5 text-[10px] font-semibold">{t("cashier.vault.reversed")}</span>
              ) : null}
              <span className="num ms-auto font-bold">
                {Number(m.amount) === 0 ? "—" : m.direction === "in" ? fmtMoney(m.amount) : fmtMoneyDeduction(m.amount)}
              </span>
              <span className="w-full truncate text-[11px] text-muted-foreground" title={m.notes ?? ""}>
                {m.notes || "—"}
                {m.created_by_user_id ? ` • ${employees[m.created_by_user_id] ?? ""}` : ""}
              </span>
              {openShiftId && !m.reversed && !m.reference_type && ["pay_in", "pay_out", "cash_drop", "vault_withdrawal"].includes(m.reason) ? (
                <Button variant="outline" size="sm" className="h-6 px-2 text-[10px]" onClick={() => setAction({ reverse: m })}>
                  {t("cashier.vault.reverse")}
                </Button>
              ) : null}
            </div>
          ))
        )}
      </div>

      {rows.length ? (
        <div className="mt-1.5 flex items-center justify-between text-[11px] text-muted-foreground">
          <span className="num">{t("cashier.vault.showing", { shown: fmtInt(rows.length), total: fmtInt(totalCount) })}</span>
          {rows.length < totalCount ? (
            <Button variant="ghost" size="sm" className="h-6 px-2 text-[11px]" onClick={() => setLimit((n) => n + PAGE)}>
              {t("cashier.vault.loadMore")}
            </Button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
