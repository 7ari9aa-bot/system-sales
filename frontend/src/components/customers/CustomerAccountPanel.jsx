import React, { useEffect, useRef, useState } from "react";
import { Loader2, Wallet } from "lucide-react";
import { formatCurrency } from "@/lib/regional";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { createIntentKeys } from "@/lib/intentKeys";
import { cn } from "@/lib/utils";
import CustomerInstallments from "./CustomerInstallments";
import CustomerEntryReverse from "./CustomerEntryReverse";
import {
  ENTRY_LABEL_KEYS,
  balanceWords,
  centsToMoney,
  mayManageAccount,
  mayTakeMoney,
  parseAmountInput,
  postingEffectCents,
  toCents,
  validatePosting,
} from "@/lib/customerAccount";

/**
 * حساب العميل — دين/عربون. The dashboard screen for the customer_accounts
 * ledger, which until now had no surface at all: the till can sell on
 * account and spend a deposit, but nobody could open an account, set the
 * ceiling, take a deposit, record an instalment, or read the statement —
 * so enabling credit sales led to a refusal nobody could fix.
 *
 * Placement: inside the customer profile itself (HAMED, 2026-12-23) —
 * clicking a customer's name in /customers opens their record on this
 * account; there is no separate account screen, sidebar entry or picker.
 * The old /customers/account address redirects into that profile.
 *
 * Money rules: amounts are integer cents (lib/customerAccount), every
 * posting is confirmed by name + amount + resulting balance before it is
 * sent, and each intention carries one Idempotency-Key (lib/intentKeys) so
 * a retry after a lost reply replays instead of posting twice. The server
 * remains the judge: permissions here only hide what the API would refuse.
 */

const STATEMENT_LIMIT = 200;

function money(cents) {
  return formatCurrency(cents / 100);
}

export default function CustomerAccountPanel({ customerId, customerName: customerNameProp, onMoneyChanged, piiRedacted = false }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";

  const [access, setAccess] = useState(null);
  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => live && setAccess(answer))
      .catch(() => live && setAccess({ unknown: true }));
    return () => {
      live = false;
    };
  }, []);
  // Switch race guard: completions for a previous customer never land here.
  const customerIdRef = useRef(customerId);
  customerIdRef.current = customerId;
  const stillThisCustomer = (id) => customerIdRef.current === id;
  const canTakeMoney = mayTakeMoney(access);
  const canManage = mayManageAccount(access);
  const accessKnown = Boolean(access && !access.unknown);

  // ---- this customer's account (the profile supplies who they are) ----
  const [account, setAccount] = useState(undefined); // undefined=loading, null=no account
  const [statement, setStatement] = useState([]);
  const [loadError, setLoadError] = useState(null);
  const [reloadTick, setReloadTick] = useState(0);
  const loadedForRef = useRef(null);

  useEffect(() => {
    if (!customerId) {
      setAccount(undefined);
      setStatement([]);
      return undefined;
    }
    let alive = true;
    setLoadError(null);
    if (loadedForRef.current !== customerId) {
      loadedForRef.current = customerId;
      setAccount(undefined);
      setStatement([]);
    }
    api(`/customer-accounts/${customerId}`)
      .then(async (data) => {
        if (!alive) return;
        setAccount(data);
        const rows = await api(
          `/customer-accounts/${customerId}/statement?limit=${STATEMENT_LIMIT}`,
        );
        if (alive) setStatement(Array.isArray(rows) ? rows : []);
      })
      .catch((e) => {
        if (!alive) return;
        // 404 is the honest "no account yet" state, not a failure.
        if (e?.status === 404) {
          setAccount(null);
          setStatement([]);
        } else {
          setAccount(undefined);
          setLoadError(e?.message || t("customerAccount.error.loadAccount"));
        }
      });
    return () => {
      alive = false;
    };
  }, [customerId, reloadTick, t]);

  const balanceCents = account ? toCents(account.balance) ?? 0 : 0;
  const balance = balanceWords(balanceCents);
  const customerName = customerNameProp || (isAr ? "عميل بدون اسم" : "Unnamed customer");

  function balancePhrase(cents) {
    const words = balanceWords(cents);
    if (words.kind === "settled") return t("customerAccount.phrase.settled");
    return t(`customerAccount.phrase.${words.kind}`, { amount: money(words.cents) });
  }

  // ---- terms (open / edit): pos:override ----
  const [limitInput, setLimitInput] = useState("");
  const [noteInput, setNoteInput] = useState("");
  const [dueDaysInput, setDueDaysInput] = useState("");
  const [termsBusy, setTermsBusy] = useState(false);
  const [termsError, setTermsError] = useState(null);
  const [notice, setNotice] = useState(null);
  useEffect(() => {
    // Seed the form from the server's terms whenever a (new) account loads;
    // a half-typed limit for one customer must never land on another.
    setLimitInput(account?.credit_limit != null ? String(account.credit_limit) : "");
    setNoteInput(account?.note || "");
    setDueDaysInput(account?.due_days != null ? String(account.due_days) : "");
    setTermsError(null);
  }, [customerId, account?.customer_id]);

  async function saveTerms(e) {
    e.preventDefault();
    if (termsBusy || !customerId) return;
    const forId = customerId;
    const rawLimit = limitInput.trim();
    let creditLimit = null;
    if (rawLimit) {
      const parsed = parseAmountInput(rawLimit);
      if (parsed.error || parsed.cents < 0) {
        setTermsError(t("customerAccount.error.limitInvalid"));
        return;
      }
      creditLimit = centsToMoney(parsed.cents);
    }
    setTermsBusy(true);
    setTermsError(null);
    setNotice(null);
    try {
      const saved = await api(`/customer-accounts/${forId}`, {
        method: "PUT",
        body: {
          credit_limit: creditLimit,
          note: noteInput.trim() || null,
          due_days: dueDaysInput.trim() === "" ? null : Number(dueDaysInput),
        },
      });
      if (!stillThisCustomer(forId)) return;
      setAccount(saved);
      setNotice(t("customerAccount.terms.saved"));
      setReloadTick((n) => n + 1);
    } catch (err) {
      if (stillThisCustomer(forId)) setTermsError(err?.message || t("customerAccount.error.termsFailed"));
    } finally {
      setTermsBusy(false);
    }
  }

  // ---- posting a movement ----
  const kinds = [
    ...(canTakeMoney ? ["payment", "deposit"] : []),
    ...(canManage ? ["adjustment"] : []),
  ];
  const [kind, setKind] = useState("payment");
  const activeKind = kinds.includes(kind) ? kind : kinds[0];
  const [amountInput, setAmountInput] = useState("");
  const [direction, setDirection] = useState("raise");
  const [reason, setReason] = useState("");
  const [postingError, setPostingError] = useState(null);
  const [confirming, setConfirming] = useState(null); // { kind, amountCents, effectCents }
  const [postingBusy, setPostingBusy] = useState(false);
  const intentKeys = useRef(createIntentKeys("cust-acct"));
  const postingRef = useRef(false);

  useEffect(() => {
    // Nothing typed for one customer carries to the next.
    setAmountInput("");
    setReason("");
    setDirection("raise");
    setPostingError(null);
    setConfirming(null);
    setNotice(null);
  }, [customerId]);

  function reviewPosting(e) {
    e.preventDefault();
    if (!activeKind || postingBusy) return;
    const parsed = parseAmountInput(amountInput);
    if (parsed.error === "invalid") {
      setPostingError(t("customerAccount.error.amountInvalid"));
      return;
    }
    const amountCents = parsed.error ? null : parsed.cents;
    const refusal = validatePosting({
      kind: activeKind,
      amountCents,
      balanceCents,
      reason,
    });
    if (refusal) {
      setPostingError(t(`customerAccount.error.${refusal}`));
      return;
    }
    setPostingError(null);
    setConfirming({
      kind: activeKind,
      amountCents,
      effectCents: postingEffectCents(activeKind, amountCents, direction),
    });
  }

  useEffect(() => {
    if (!confirming) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape" && !postingBusy) {
        event.stopPropagation();
        setConfirming(null);
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [confirming, postingBusy]);

  async function postConfirmed() {
    if (!confirming || postingRef.current || !customerId) return;
    const forId = customerId;
    const { kind: postKind, amountCents } = confirming;
    const body =
      postKind === "adjustment"
        ? { amount: centsToMoney(confirming.effectCents), reason: reason.trim() }
        : { amount: centsToMoney(amountCents) };
    const path =
      postKind === "payment"
        ? `/customer-accounts/${customerId}/payments`
        : postKind === "deposit"
          ? `/customer-accounts/${customerId}/deposits`
          : `/customer-accounts/${customerId}/adjustments`;
    const slot = `${forId}:${postKind}`;
    const key = intentKeys.current.take(slot, body);
    postingRef.current = true;
    setPostingBusy(true);
    setPostingError(null);
    try {
      await api(path, { method: "POST", body, headers: { "Idempotency-Key": key } });
      intentKeys.current.done(slot);
      if (!stillThisCustomer(forId)) return;
      setConfirming(null);
      setAmountInput("");
      setReason("");
      setNotice(t(`customerAccount.done.${postKind}`, { name: customerName }));
      setReloadTick((n) => n + 1);
      // Collection moved the balance: the profile and the customers
      // list (summary counters + row) must refresh, not keep showing
      // pre-collection numbers until a manual reload.
      onMoneyChanged?.();
    } catch (err) {
      // The key is kept: pressing confirm again retries the SAME intention,
      // so a posting that landed but whose reply was lost replays instead
      // of doubling. Editing the amount mints a fresh key by fingerprint.
      if (stillThisCustomer(forId)) setPostingError(err?.message || t("customerAccount.error.postFailed"));
    } finally {
      postingRef.current = false;
      setPostingBusy(false);
    }
  }

  const reversedIds = new Set(statement.map((e) => e.reverses_entry_id).filter(Boolean));
  const [statementBusy, setStatementBusy] = useState(false);

  async function loadOlderStatement() {
    const last = statement[statement.length - 1];
    if (!last || statementBusy) return;
    const forId = customerId;
    setStatementBusy(true);
    try {
      const rows = await api(
        `/customer-accounts/${forId}/statement?limit=${STATEMENT_LIMIT}&before_seq=${last.seq}`,
      );
      if (Array.isArray(rows) && stillThisCustomer(forId)) setStatement((prev) => [...prev, ...rows]);
    } catch (err) {
      if (stillThisCustomer(forId)) setLoadError(err?.message || t("customerAccount.error.loadAccount"));
    } finally {
      setStatementBusy(false);
    }
  }

  function downloadStatementCsv() {
    const lines = [["date", "type", "amount", "balance_after", "reason"]];
    for (const e of statement) {
      lines.push([e.created_at, e.entry_type, e.amount, e.balance_after,
        // Reason is staff-typed text: guard the spreadsheet formula
        // door (leading whitespace included) like every other export.
        `"${(/^[=+\-@|]/.test(String(e.reason || "").trimStart()) ? "'" : "") + String(e.reason || "").replaceAll('"', '""')}"`]);
    }
    const blob = new Blob(["\ufeff" + lines.map((l) => l.join(",")).join("\n")],
      { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `statement-${customerName}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function printStatement() {
    const rows = statement.map((e) =>
      `<tr><td>${new Date(e.created_at).toLocaleString(isAr ? "ar-EG-u-nu-latn" : "en-US")}</td>` +
      `<td>${ENTRY_LABEL_KEYS[e.entry_type] ? t(ENTRY_LABEL_KEYS[e.entry_type]) : e.entry_type}</td>` +
      `<td dir="ltr">${e.amount}</td><td dir="ltr">${e.balance_after}</td>` +
      `<td>${String(e.reason || "").replaceAll("<", "&lt;")}</td></tr>`).join("");
    const win = window.open("", "_blank");
    if (!win) return;
    win.document.write(
      `<!doctype html><html dir="${isAr ? "rtl" : "ltr"}" lang="${lang}"><head><meta charset="utf-8">` +
      `<title>${t("customerAccount.statement.title")} — ${customerName.replaceAll("<", "&lt;")}</title>` +
      `<style>body{font-family:system-ui;padding:24px}table{width:100%;border-collapse:collapse}` +
      `td,th{border-bottom:1px solid GrayText;padding:6px;text-align:start}</style></head><body>` +
      `<h2>${t("customerAccount.statement.title")} — ${customerName.replaceAll("<", "&lt;")}</h2>` +
      `<p>${balancePhrase(balanceCents)}</p><table><tbody>${rows}</tbody></table>` +
      `<script>window.print()</script></body></html>`,
    );
    win.document.close();
  }


  return (
    <div className="grid w-full gap-3 lg:grid-cols-2">
      <div className="lg:col-span-2">
        <h4 className="text-[16px] font-semibold leading-6">{t("customerAccount.title")}</h4>
        <p className="mt-0.5 text-[14px] text-muted-foreground">{t("customerAccount.subtitle")}</p>
      </div>

      {loadError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl lg:col-span-2 border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => setReloadTick((n) => n + 1)}
            className="shrink-0 font-semibold underline hover:opacity-80"
          >
            {t("customerAccount.retry")}
          </button>
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-xl border border-success/30 bg-success/10 px-4 py-3 text-sm text-success lg:col-span-2">
          {notice}
        </div>
      )}

      {account === undefined && !loadError && (
        <p role="status" className="flex items-center gap-2 text-[14px] text-muted-foreground">
          <Loader2 className="h-4 w-4 motion-safe:animate-spin" />
          {t("customerAccount.loadingAccount")}
        </p>
      )}

      {account === null && (
        <section className="rounded-xl border border-border bg-card p-4">
          <Wallet className="h-8 w-8 text-muted-foreground/50" />
          <h5 className="mt-2 text-[14px] font-semibold leading-5">{t("customerAccount.noAccount.title")}</h5>
          <p className="mt-1 max-w-xl text-[14px] text-muted-foreground">
            {t("customerAccount.noAccount.body")}
          </p>
          {accessKnown && !canManage && (
            <p className="mt-2 text-[14px] font-medium">{t("customerAccount.noAccount.noPermission")}</p>
          )}
          {!accessKnown && (
            <p className="mt-2 text-[14px] font-medium">{t("customerAccount.accessUnknown")}</p>
          )}
        </section>
      )}

      {account && (
        <section
          aria-label={t("customerAccount.balanceLabel")}
          className="rounded-xl border border-border bg-card p-4 lg:col-span-2"
        >
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-[12px] font-medium text-muted-foreground">
                {t("customerAccount.balanceLabel")}
              </div>
              {balance.kind === "settled" ? (
                <>
                  <div className="text-[20px] font-bold leading-7">{t("customerAccount.balance.settled")}</div>
                  <div className="text-[12px] text-muted-foreground">{t("customerAccount.balance.settledHint")}</div>
                </>
              ) : (
                <>
                  <div
                    className={cn(
                      "text-[24px] font-bold leading-8 tabular-nums",
                      balance.kind === "owes" ? "text-destructive" : "text-success",
                    )}
                  >
                    {money(balance.cents)}
                  </div>
                  <div className="text-[14px] font-semibold">{t(`customerAccount.balance.${balance.kind}`)}</div>
                </>
              )}
            </div>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[14px]">
              <dt className="text-muted-foreground">{t("customerAccount.creditLimit")}</dt>
              <dd className="text-end font-semibold tabular-nums">
                {account.credit_limit != null ? money(toCents(account.credit_limit) ?? 0) : t("customerAccount.noLimit")}
              </dd>
              {account.available_credit != null && (
                <>
                  <dt className="text-muted-foreground">{t("customerAccount.availableCredit")}</dt>
                  <dd className="text-end font-semibold tabular-nums">
                    {money(toCents(account.available_credit) ?? 0)}
                  </dd>
                </>
              )}
              {account.note && (
                <>
                  <dt className="text-muted-foreground">{t("customerAccount.note")}</dt>
                  <dd className="text-end font-medium">{account.note}</dd>
                </>
              )}
            </dl>
          </div>
        </section>
      )}

      {account !== undefined && canManage && (
        <section className="rounded-xl border border-border bg-card p-4">
          <h5 className="text-[14px] font-semibold leading-5">
            {account ? t("customerAccount.terms.title") : t("customerAccount.terms.openTitle")}
          </h5>
          <form onSubmit={saveTerms} className="mt-3 flex flex-wrap items-end gap-3">
            <label className="block">
              <span className="text-[14px] font-medium text-muted-foreground">
                {t("customerAccount.terms.limitLabel")}
              </span>
              <input
                value={limitInput}
                onChange={(e) => setLimitInput(e.target.value)}
                inputMode="decimal"
                dir="ltr"
                placeholder={t("customerAccount.noLimit")}
                className="mt-1 h-10 w-40 rounded-xl border border-border bg-card px-3 text-[14px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40"
              />
            </label>
            <label className="block min-w-52 flex-1">
              <span className="text-[14px] font-medium text-muted-foreground">
                {t("customerAccount.terms.noteLabel")}
              </span>
              <input
                value={noteInput}
                onChange={(e) => setNoteInput(e.target.value)}
                maxLength={255}
                className="mt-1 h-10 w-full rounded-xl border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
              />
            </label>
            <label className="block">
              <span className="text-[14px] font-medium text-muted-foreground">
                {isAr ? "أيام الاستحقاق" : "Due days"}
              </span>
              <input
                value={dueDaysInput}
                onChange={(e) => setDueDaysInput(e.target.value)}
                type="number" min="0" max="365" dir="ltr"
                className="mt-1 h-10 w-24 rounded-xl border border-border bg-card px-3 text-[14px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40"
              />
            </label>
            <button
              type="submit"
              disabled={termsBusy}
              className="inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-4 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
            >
              {termsBusy && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
              {account ? t("customerAccount.terms.save") : t("customerAccount.terms.open")}
            </button>
          </form>
          <p className="mt-2 text-[12px] text-muted-foreground">{t("customerAccount.terms.limitHint")}</p>
          {termsError && (
            <div role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[14px] text-destructive">
              {termsError}
            </div>
          )}
        </section>
      )}

      {account && kinds.length > 0 && (
        <section className="rounded-xl border border-border bg-card p-4">
          <h5 className="text-[14px] font-semibold leading-5">{t("customerAccount.posting.title")}</h5>
          <div role="tablist" aria-label={t("customerAccount.posting.title")} className="mt-3 flex flex-wrap gap-2">
            {kinds.map((k) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={activeKind === k}
                onClick={() => {
                  setKind(k);
                  setPostingError(null);
                }}
                className={cn(
                  "min-h-9 rounded-lg px-3 py-1.5 text-[14px] font-medium transition-colors",
                  activeKind === k
                    ? "bg-primary font-semibold text-primary-foreground"
                    : "border border-border/60 bg-surface text-muted-foreground hover:text-foreground",
                )}
              >
                {t(`customerAccount.kind.${k}`)}
              </button>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-muted-foreground">
            {t(`customerAccount.kind.${activeKind}Hint`)}
          </p>
          <form onSubmit={reviewPosting} className="mt-3 flex flex-wrap items-end gap-3">
            {activeKind === "adjustment" && (
              <div className="flex gap-2" role="group" aria-label={t("customerAccount.kind.adjustment")}>
                {["raise", "lower"].map((d) => (
                  <button
                    key={d}
                    type="button"
                    aria-pressed={direction === d}
                    onClick={() => setDirection(d)}
                    className={cn(
                      "min-h-10 rounded-lg px-3 text-[14px] font-medium",
                      direction === d
                        ? "bg-primary/10 font-semibold text-primary"
                        : "border border-border/60 bg-surface text-muted-foreground",
                    )}
                  >
                    {t(`customerAccount.direction.${d}`)}
                  </button>
                ))}
              </div>
            )}
            <label className="block">
              <span className="text-[14px] font-medium text-muted-foreground">
                {t("customerAccount.amountLabel")}
              </span>
              <input
                value={amountInput}
                onChange={(e) => setAmountInput(e.target.value)}
                inputMode="decimal"
                dir="ltr"
                className="mt-1 h-10 w-40 rounded-xl border border-border bg-card px-3 text-[14px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40"
              />
            </label>
            {activeKind === "adjustment" && (
              <label className="block min-w-52 flex-1">
                <span className="text-[14px] font-medium text-muted-foreground">
                  {t("customerAccount.reasonLabel")}
                </span>
                <input
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder={t("customerAccount.reasonPlaceholder")}
                  maxLength={500}
                  className="mt-1 h-10 w-full rounded-xl border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
            )}
            <button
              type="submit"
              disabled={postingBusy}
              className="inline-flex h-10 items-center rounded-xl bg-primary px-4 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
            >
              {t("customerAccount.review")}
            </button>
          </form>
          {postingError && !confirming && (
            <div role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[14px] text-destructive">
              {postingError}
            </div>
          )}
        </section>
      )}

      {account && (
        <div className="lg:col-span-2">
        <CustomerInstallments
          customerId={customerId}
          owesCents={Math.max(balanceCents, 0)}
          canManage={canManage}
          canRemind={canTakeMoney && !piiRedacted}
          reloadTick={reloadTick}
        />
        </div>
      )}

      {account && (
        <section className="rounded-xl border border-border bg-card lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
            <h5 className="text-[14px] font-semibold leading-5">{t("customerAccount.statement.title")}</h5>
            <span className="flex items-center gap-2">
              {statement.length >= STATEMENT_LIMIT && (
                <span className="text-[12px] text-muted-foreground">
                  {t("customerAccount.statement.latest", { n: STATEMENT_LIMIT })}
                </span>
              )}
              <button type="button" onClick={printStatement}
                className="min-h-8 rounded-lg border border-border px-2.5 text-[12px] font-semibold hover:bg-surface">
                {isAr ? "طباعة" : "Print"}
              </button>
              <button type="button" onClick={downloadStatementCsv}
                className="min-h-8 rounded-lg border border-border px-2.5 text-[12px] font-semibold hover:bg-surface">
                CSV
              </button>
            </span>
          </div>
          {statement.length === 0 ? (
            <p className="px-5 pb-5 text-[14px] text-muted-foreground">
              {t("customerAccount.statement.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {statement.map((entry) => {
                const amountCents = toCents(entry.amount) ?? 0;
                const afterCents = toCents(entry.balance_after) ?? 0;
                return (
                  <li key={entry.id} className="flex items-start justify-between gap-3 px-5 py-3">
                    <div className="min-w-0">
                      <div className="text-[14px] font-semibold">
                        {ENTRY_LABEL_KEYS[entry.entry_type]
                          ? t(ENTRY_LABEL_KEYS[entry.entry_type])
                          : entry.entry_type}
                      </div>
                      <div className="text-[12px] text-muted-foreground">
                        {new Date(entry.created_at).toLocaleString(
                          isAr ? "ar-EG-u-nu-latn" : "en-US",
                          { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" },
                        )}
                        {entry.reason ? ` — ${entry.reason}` : ""}
                      </div>
                      <div className="text-[12px] text-muted-foreground">
                        {t("customerAccount.statement.balanceAfter", {
                          balance: balancePhrase(afterCents),
                        })}
                      </div>
                    </div>
                    <div
                      className={cn(
                        "shrink-0 text-[14px] font-bold tabular-nums",
                        amountCents > 0 ? "text-destructive" : "text-success",
                      )}
                      dir="ltr"
                    >
                      {amountCents > 0 ? "+" : "−"}
                      {money(Math.abs(amountCents))}
                      {reversedIds.has(entry.id) && (
                        <span className="mt-1 inline-block rounded-md bg-surface px-1.5 py-0.5 text-[12px] font-semibold text-muted-foreground">
                          {t("customerAccount.reverse.reversed")}
                        </span>
                      )}
                      {canManage && entry.entry_type !== "reversal" && !reversedIds.has(entry.id) && (
                        <CustomerEntryReverse
                          entry={entry}
                          customerName={customerName}
                          balanceCents={balanceCents}
                          onDone={() => {
                            setNotice(t("customerAccount.reverse.done", { name: customerName }));
                            setReloadTick((n) => n + 1);
                            onMoneyChanged?.();
                          }}
                        />
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
          {statement.length >= STATEMENT_LIMIT && (
            <div className="border-t border-border p-3 text-center">
              <button type="button" disabled={statementBusy} onClick={loadOlderStatement}
                className="min-h-9 rounded-lg border border-border px-4 text-[14px] font-semibold hover:bg-surface disabled:opacity-50">
                {isAr ? "تحميل حركات أقدم" : "Load older entries"}
              </button>
            </div>
          )}
        </section>
      )}

      {confirming && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/50 " onClick={() => !postingBusy && setConfirming(null)} />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="customer-account-confirm-title"
            className="relative w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-6 text-foreground shadow-2xl"
          >
            <h3 id="customer-account-confirm-title" className="font-display text-[16px] font-bold">
              {t("customerAccount.confirm.title")}
            </h3>
            <p className="text-[14px] leading-relaxed">
              {t("customerAccount.confirm.body", {
                action: t(`customerAccount.kind.${confirming.kind}`),
                amount: money(confirming.amountCents),
                name: customerName,
                before: balancePhrase(balanceCents),
                after: balancePhrase(balanceCents + confirming.effectCents),
              })}
            </p>
            {confirming.kind === "adjustment" && reason.trim() && (
              <p className="text-[14px] text-muted-foreground">
                {t("customerAccount.reasonLabel")}: {reason.trim()}
              </p>
            )}
            {postingError && (
              <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[14px] text-destructive">
                {postingError}
              </div>
            )}
            <div className="flex justify-end gap-3">
              <button
                type="button"
                disabled={postingBusy}
                onClick={() => setConfirming(null)}
                className="h-9 rounded-xl border border-border px-4 text-[14px] font-medium hover:bg-surface disabled:opacity-60"
              >
                {t("customerAccount.confirm.cancel")}
              </button>
              <button
                type="button"
                disabled={postingBusy}
                onClick={postConfirmed}
                className="inline-flex h-9 items-center gap-2 rounded-xl bg-primary px-4 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                {postingBusy && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
                {postingBusy ? t("customerAccount.postingBusy") : t("customerAccount.confirm.post")}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
