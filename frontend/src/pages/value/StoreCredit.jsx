import React, { useCallback, useEffect, useState } from "react";
import { PageHeader, SectionCard } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import {
  CustomerPicker,
  CustomerValueNav,
  ErrorNote,
  VariantPicker,
  inputClass,
  merchantCurrency,
  moneyText,
  useAttemptKey,
  useL,
} from "./shared";

const KIND = {
  issue: ["إصدار رصيد", "Issued"],
  redeem: ["استبدال", "Redeemed"],
  adjust: ["تسوية", "Adjustment"],
  refund: ["استرداد إلى الرصيد", "Refund to credit"],
  no_receipt_return: ["إرجاع دون فاتورة", "No-receipt return"],
  loyalty_redemption: ["تحويل نقاط الولاء", "Loyalty conversion"],
};

/**
 * «رصيد المتجر» — the shop's outstanding credit liability, per customer,
 * with the full entry ledger. Issuing and adjusting are manager actions
 * on the server; this page only shows what the server confirms.
 */
export default function StoreCredit() {
  const L = useL();
  const [accounts, setAccounts] = useState([]);
  const [totalAccounts, setTotalAccounts] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [liability, setLiability] = useState([]);
  const [customer, setCustomer] = useState(null);
  const [detail, setDetail] = useState(null);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [returnItem, setReturnItem] = useState("");
  const [returnAmount, setReturnAmount] = useState("");
  const [returnCondition, setReturnCondition] = useState("sellable");
  const [returnVariant, setReturnVariant] = useState(null);
  const [returnQuantity, setReturnQuantity] = useState("1");
  const [warehouses, setWarehouses] = useState([]);
  const [returnWarehouse, setReturnWarehouse] = useState("");
  const [issueKey, rotateIssueKey] = useAttemptKey(
    JSON.stringify([customer?.id, amount, reason])
  );
  const [returnKey, rotateReturnKey] = useAttemptKey(
    JSON.stringify([
      customer?.id,
      returnItem,
      returnAmount,
      returnCondition,
      returnVariant?.id,
      returnQuantity,
      returnWarehouse,
    ])
  );

  const load = useCallback(async () => {
    try {
      const data = await api("/customer-value/store-credit/accounts?limit=200&offset=0");
      setAccounts(data.accounts || []);
      setTotalAccounts(data.total_accounts ?? (data.accounts || []).length);
      setLiability(data.liability || []);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل أرصدة المتجر.", "Could not load store credit."));
    }
  }, []);

  const loadMoreAccounts = async () => {
    setLoadingMore(true);
    try {
      const data = await api(
        `/customer-value/store-credit/accounts?limit=200&offset=${accounts.length}`
      );
      setAccounts((prev) => [...prev, ...(data.accounts || [])]);
      setTotalAccounts(data.total_accounts ?? totalAccounts);
      setLiability(data.liability || liability);
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل المزيد من الحسابات.", "Could not load more accounts."));
    } finally {
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    load();
    api("/warehouses")
      .then((data) =>
        setWarehouses(
          (Array.isArray(data) ? data : []).filter((w) => w.is_active !== false)
        )
      )
      .catch(() => setWarehouses([]));
  }, [load]);

  useEffect(() => {
    if (!customer) {
      setDetail(null);
      return;
    }
    api(
        `/customer-value/store-credit/customers/${customer.id}` +
          (merchantCurrency() ? `?currency=${merchantCurrency()}` : "")
      )
      .then(setDetail)
      .catch((e) => setError(e?.message || L("تعذّر تحميل رصيد العميل.", "Could not load the customer balance.")));
  }, [customer]);

  const issue = async () => {
    if (!customer || !(Number(amount) > 0) || !reason.trim()) return;
    setBusy(true);
    try {
      await api("/customer-value/store-credit/issue", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customer.id,
          amount,
          currency: merchantCurrency(),
          reason: reason.trim(),
          idempotency_key: issueKey,
        }),
      });
      rotateIssueKey();
      setAmount("");
      setReason("");
      const [fresh] = await Promise.all([
        api(
        `/customer-value/store-credit/customers/${customer.id}` +
          (merchantCurrency() ? `?currency=${merchantCurrency()}` : "")
      ),
        load(),
      ]);
      setDetail(fresh);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر إصدار الرصيد.", "Could not issue the credit."));
    } finally {
      setBusy(false);
    }
  };

  const noReceiptReturn = async () => {
    if (!customer || !returnItem.trim() || !(Number(returnAmount) > 0)) return;
    setBusy(true);
    try {
      await api("/customer-value/no-receipt-returns", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customer.id,
          item_description: returnItem.trim(),
          quantity: Number(returnQuantity) || 1,
          condition: returnCondition,
          credit_amount: returnAmount,
          currency: merchantCurrency(),
          variant_id: returnVariant?.id || null,
          warehouse_id: returnWarehouse || null,
          idempotency_key: returnKey,
        }),
      });
      rotateReturnKey();
      setReturnItem("");
      setReturnAmount("");
      setReturnVariant(null);
      setReturnQuantity("1");
      const [fresh] = await Promise.all([
        api(
        `/customer-value/store-credit/customers/${customer.id}` +
          (merchantCurrency() ? `?currency=${merchantCurrency()}` : "")
      ),
        load(),
      ]);
      setDetail(fresh);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تسجيل الإرجاع.", "Could not record the return."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex w-full flex-col gap-3">
      <PageHeader
        title={L("رصيد المتجر", "Store credit")}
        subtitle={L(
          "رصيد يحتفظ به العميل لدى المتجر ويستبدله في مشتريات لاحقة. كل حركة مسجلة في دفتر لا يُعدَّل.",
          "Credit a customer holds with the shop and spends on later purchases. Every movement is recorded in an append-only ledger."
        )}
      />
      <CustomerValueNav />
      <ErrorNote error={error} />

      <SectionCard title={L("إجمالي الرصيد المستحق للعملاء", "Total credit owed to customers")}>
        {liability.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L("لا يوجد رصيد مستحق لأي عميل حاليًا.", "No customer holds store credit right now.")}
          </p>
        ) : (
          <ul className="flex flex-wrap gap-3">
            {liability.map((row) => (
              <li key={row.currency} className="rounded-xl bg-surface px-4 py-3">
                <span className="block text-[20px] font-bold tabular-nums">
                  {moneyText(row.total_balance, row.currency)}
                </span>
                <span className="text-[12px] text-muted-foreground">
                  {L(`لدى ${row.accounts} عميل`, `across ${row.accounts} customers`)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <SectionCard title={L("إصدار رصيد لعميل", "Issue credit to a customer")}>
        <div className="flex flex-col gap-3">
          <CustomerPicker value={customer} onChange={setCustomer} />
          {detail && (
            <p className="text-[13px]">
              {L("الرصيد الحالي: ", "Current balance: ")}
              <strong className="tabular-nums">{moneyText(detail.balance, detail.currency)}</strong>
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-[12.5px] font-medium">
              {L("المبلغ", "Amount")}
              <input
                type="number"
                min="0"
                step="0.01"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                className={`${inputClass} mt-1.5`}
              />
            </label>
            <label className="block text-[12.5px] font-medium">
              {L("السبب", "Reason")}
              <input
                value={reason}
                maxLength={255}
                onChange={(e) => setReason(e.target.value)}
                placeholder={L("مثال: تعويض عن تأخير التسليم", "e.g. compensation for a late delivery")}
                className={`${inputClass} mt-1.5`}
              />
            </label>
          </div>
          <button
            type="button"
            disabled={busy || !customer || !(Number(amount) > 0) || !reason.trim()}
            onClick={issue}
            className="self-start rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-50"
          >
            {L("إصدار الرصيد", "Issue credit")}
          </button>
        </div>
      </SectionCard>

      <SectionCard title={L("إرجاع دون فاتورة", "No-receipt return")}>
        <p className="text-[12.5px] leading-5 text-muted-foreground">
          {L(
            "يُسوّى الإرجاع دون فاتورة برصيد متجر فقط، لا نقدًا أبدًا، وبموافقة مدير. اختر العميل أعلاه أولًا.",
            "A no-receipt return is settled as store credit only, never cash, with manager approval. Choose the customer above first."
          )}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <label className="block text-[12.5px] font-medium">
            {L("وصف القطعة المرتجعة", "Returned item")}
            <input value={returnItem} maxLength={255} onChange={(e) => setReturnItem(e.target.value)} className={`${inputClass} mt-1.5`} />
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("قيمة الرصيد", "Credit value")}
            <input type="number" min="0" step="0.01" value={returnAmount} onChange={(e) => setReturnAmount(e.target.value)} className={`${inputClass} mt-1.5`} />
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("حالة القطعة", "Item condition")}
            <select value={returnCondition} onChange={(e) => setReturnCondition(e.target.value)} className={`${inputClass} mt-1.5`}>
              <option value="sellable">{L("صالحة للبيع", "Sellable")}</option>
              <option value="damaged">{L("تالفة", "Damaged")}</option>
            </select>
          </label>
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <label className="block text-[12.5px] font-medium">
            {L("الصنف المحدد (لإعادته إلى المخزون)", "Identified item (to restock)")}
            <span className="mt-1.5 block">
              <VariantPicker value={returnVariant} onChange={setReturnVariant} />
            </span>
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("الكمية", "Quantity")}
            <input
              type="number"
              min="1"
              max="1000"
              step="1"
              value={returnQuantity}
              onChange={(e) => setReturnQuantity(e.target.value)}
              className={`${inputClass} mt-1.5`}
            />
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("المخزن", "Warehouse")}
            <select
              value={returnWarehouse}
              onChange={(e) => setReturnWarehouse(e.target.value)}
              className={`${inputClass} mt-1.5`}
            >
              <option value="">{L("المخزن الافتراضي", "Default warehouse")}</option>
              {warehouses.map((warehouse) => (
                <option key={warehouse.id} value={warehouse.id}>
                  {warehouse.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <button
          type="button"
          disabled={
            busy ||
            !customer ||
            !returnItem.trim() ||
            !(Number(returnAmount) > 0) ||
            !(Number(returnQuantity) >= 1)
          }
          onClick={noReceiptReturn}
          className="mt-3 rounded-xl border border-border bg-card px-4 py-2 text-[13px] font-semibold hover:border-primary disabled:opacity-50"
        >
          {L("تسجيل الإرجاع وإصدار الرصيد", "Record return and issue credit")}
        </button>
      </SectionCard>

      {detail && detail.entries.length > 0 && (
        <SectionCard title={L("حركات رصيد العميل", "Customer credit movements")}>
          <ul className="flex flex-col divide-y divide-dashed divide-border">
            {detail.entries.map((entry) => (
              <li key={entry.id} className="flex items-center gap-3 py-2.5 text-[13px]">
                <span className="min-w-0 flex-1">
                  {L(...(KIND[entry.kind] || [entry.kind, entry.kind]))}
                  {entry.reason ? <span className="text-muted-foreground"> — {entry.reason}</span> : null}
                </span>
                <span className="tabular-nums">{moneyText(entry.amount, entry.currency)}</span>
                <span className="text-muted-foreground tabular-nums">
                  {L("الرصيد بعدها", "balance after")} {moneyText(entry.balance_after, entry.currency)}
                </span>
              </li>
            ))}
          </ul>
          {detail.total_entries > detail.entries.length && (
            <p className="mt-2 text-[12.5px] text-muted-foreground">
              {L(
                `تُعرض أحدث ${detail.entries.length} حركة من ${detail.total_entries}`,
                `Showing the latest ${detail.entries.length} of ${detail.total_entries} movements`
              )}
            </p>
          )}
        </SectionCard>
      )}

      <SectionCard title={L("الحسابات ذات الرصيد", "Accounts holding credit")}>
        {accounts.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L("لا توجد حسابات رصيد بعد.", "No credit accounts yet.")}
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-dashed divide-border">
            {accounts.map((account) => (
              <li key={account.id} className="flex items-center gap-3 py-2.5 text-[13px]">
                <span className="min-w-0 flex-1 truncate">{account.customer_name || account.customer_id}</span>
                <span className="font-semibold tabular-nums">
                  {moneyText(account.balance, account.currency)}
                </span>
              </li>
            ))}
          </ul>
        )}
        {accounts.length < totalAccounts && (
          <div className="mt-3 flex items-center gap-3">
            <p className="text-[12.5px] text-muted-foreground">
              {L(
                `يُعرض ${accounts.length} من ${totalAccounts} حساب`,
                `Showing ${accounts.length} of ${totalAccounts} accounts`
              )}
            </p>
            <button
              type="button"
              disabled={loadingMore}
              onClick={loadMoreAccounts}
              className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary disabled:opacity-50"
            >
              {loadingMore ? L("جارٍ التحميل…", "Loading…") : L("تحميل المزيد", "Load more")}
            </button>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
