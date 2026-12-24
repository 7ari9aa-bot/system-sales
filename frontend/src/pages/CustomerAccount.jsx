import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, Search, Users, Wallet, X } from "lucide-react";
import { PageHeader, Badge } from "@/components/dashboard/ui";
import { formatCurrency } from "@/lib/regional";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { createIntentKeys } from "@/lib/intentKeys";
import { customerInitials } from "@/lib/customerIdentity";
import CustomerEntryReverse from "@/components/customers/CustomerEntryReverse";
import { cn } from "@/lib/utils";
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
 * Placement: under /customers (the account belongs to a customer; the
 * sidebar entry sits beside العملاء and the customer record links here with
 * ?customer=<id>). No new top-level route prefix.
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

export default function CustomerAccount() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [searchParams, setSearchParams] = useSearchParams();
  const customerId = searchParams.get("customer");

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
  const canTakeMoney = mayTakeMoney(access);
  const canManage = mayManageAccount(access);

  // ---- customer picker (the server searches the whole book) ----
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [results, setResults] = useState(null);
  const [searchError, setSearchError] = useState(null);
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQuery(query.trim()), 300);
    return () => window.clearTimeout(id);
  }, [query]);
  useEffect(() => {
    if (customerId) return undefined;
    let alive = true;
    setSearching(true);
    setSearchError(null);
    const params = new URLSearchParams({ limit: "20", segment: "all", sort: "ltv_desc" });
    if (debouncedQuery) params.set("search", debouncedQuery);
    api(`/customers?${params.toString()}`)
      .then((response) => alive && setResults(response?.items || []))
      .catch((e) => alive && setSearchError(e?.message || t("customerAccount.error.loadCustomers")))
      .finally(() => alive && setSearching(false));
    return () => {
      alive = false;
    };
  }, [customerId, debouncedQuery, t]);

  // ---- the selected customer + their account ----
  const [customer, setCustomer] = useState(null);
  const [account, setAccount] = useState(undefined); // undefined=loading, null=no account
  const [statement, setStatement] = useState([]);
  const [loadError, setLoadError] = useState(null);
  const [customerFailed, setCustomerFailed] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);
  const loadedForRef = useRef(null);

  useEffect(() => {
    if (!customerId) {
      setCustomer(null);
      setAccount(undefined);
      setStatement([]);
      return undefined;
    }
    let alive = true;
    setLoadError(null);
    if (loadedForRef.current !== customerId) {
      loadedForRef.current = customerId;
      setCustomer(null);
      setCustomerFailed(false);
      setAccount(undefined);
      setStatement([]);
    }
    api(`/customers/${customerId}`)
      .then((data) => alive && setCustomer(data))
      .catch((e) => {
        if (!alive) return;
        setCustomerFailed(true);
        setLoadError(e?.message || t("customerAccount.error.loadCustomer"));
      });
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
  const customerName = customer?.name || (isAr ? "عميل بدون اسم" : "Unnamed customer");

  function balancePhrase(cents) {
    const words = balanceWords(cents);
    if (words.kind === "settled") return t("customerAccount.phrase.settled");
    return t(`customerAccount.phrase.${words.kind}`, { amount: money(words.cents) });
  }

  // ---- terms (open / edit): pos:override ----
  const [limitInput, setLimitInput] = useState("");
  const [noteInput, setNoteInput] = useState("");
  const [termsBusy, setTermsBusy] = useState(false);
  const [termsError, setTermsError] = useState(null);
  const [notice, setNotice] = useState(null);
  useEffect(() => {
    // Seed the form from the server's terms whenever a (new) account loads;
    // a half-typed limit for one customer must never land on another.
    setLimitInput(account?.credit_limit != null ? String(account.credit_limit) : "");
    setNoteInput(account?.note || "");
    setTermsError(null);
  }, [customerId, account?.customer_id]);

  async function saveTerms(e) {
    e.preventDefault();
    if (termsBusy || !customerId) return;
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
      const saved = await api(`/customer-accounts/${customerId}`, {
        method: "PUT",
        body: { credit_limit: creditLimit, note: noteInput.trim() || null },
      });
      setAccount(saved);
      setNotice(t("customerAccount.terms.saved"));
      setReloadTick((n) => n + 1);
    } catch (err) {
      setTermsError(err?.message || t("customerAccount.error.termsFailed"));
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
      if (event.key === "Escape" && !postingBusy) setConfirming(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [confirming, postingBusy]);

  async function postConfirmed() {
    if (!confirming || postingBusy || !customerId) return;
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
    const slot = `${customerId}:${postKind}`;
    const key = intentKeys.current.take(slot, body);
    setPostingBusy(true);
    setPostingError(null);
    try {
      await api(path, { method: "POST", body, headers: { "Idempotency-Key": key } });
      intentKeys.current.done(slot);
      setConfirming(null);
      setAmountInput("");
      setReason("");
      setNotice(t(`customerAccount.done.${postKind}`, { name: customerName }));
      setReloadTick((n) => n + 1);
    } catch (err) {
      // The key is kept: pressing confirm again retries the SAME intention,
      // so a posting that landed but whose reply was lost replays instead
      // of doubling. Editing the amount mints a fresh key by fingerprint.
      setPostingError(err?.message || t("customerAccount.error.postFailed"));
    } finally {
      setPostingBusy(false);
    }
  }

  return (
    <div className="flex w-full flex-col gap-3 animate-fade-in">
      <PageHeader title={t("customerAccount.title")} subtitle={t("customerAccount.subtitle")} />

      {!customerId && (
        <section className="rounded-2xl border border-border bg-card p-4 shadow-2xs">
          <label className="block">
            <span className="sr-only">{t("customerAccount.searchLabel")}</span>
            <span className="relative block">
              <Search className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("customerAccount.searchPlaceholder")}
                className="h-10 w-full rounded-xl border border-border bg-surface ps-9 pe-9 text-[13px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label={isAr ? "مسح البحث" : "Clear search"}
                  className="absolute end-1.5 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-black/5"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </span>
          </label>

          {searchError && (
            <div role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
              {searchError}
            </div>
          )}
          {searching && (
            <p role="status" className="mt-3 flex items-center gap-2 text-[12px] text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              {t("customerAccount.searching")}
            </p>
          )}
          {!searching && results !== null && results.length === 0 && (
            <div className="p-4 text-center">
              <Users className="mx-auto h-8 w-8 text-muted-foreground/50" />
              <p className="mt-2 text-[13px] text-muted-foreground">
                {debouncedQuery
                  ? t("customerAccount.noResults", { q: debouncedQuery })
                  : t("customerAccount.pickFirst")}
              </p>
            </div>
          )}
          {results !== null && results.length > 0 && (
            <>
              <p className="mt-3 text-[12px] text-muted-foreground">{t("customerAccount.pickFirst")}</p>
              <ul className="mt-2 divide-y divide-border">
                {results.map((row) => (
                  <li key={row.id}>
                    <button
                      type="button"
                      onClick={() => setSearchParams({ customer: row.id })}
                      className="flex w-full items-center gap-3 px-2 py-3 text-start hover:bg-surface/60"
                    >
                      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-primary/10 text-[13px] font-bold text-primary">
                        {customerInitials(row.name)}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[14px] font-semibold">
                          {row.name || (isAr ? "عميل بدون اسم" : "Unnamed")}
                        </span>
                        <span className="block truncate text-[12px] text-muted-foreground" dir="ltr">
                          {row.phone || row.email || "—"}
                        </span>
                      </span>
                      {row.is_blocked && <Badge tone="destructive">{t("customerAccount.blocked")}</Badge>}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}

      {customerId && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setSearchParams({})}
              className="inline-flex h-9 items-center rounded-xl border border-border bg-card px-3.5 text-[13px] font-semibold hover:bg-surface"
            >
              {t("customerAccount.changeCustomer")}
            </button>
            {customer && (
              <span className="flex items-center gap-2 text-[14px] font-semibold">
                <span className="grid h-9 w-9 place-items-center rounded-2xl bg-primary/10 text-[12px] font-bold text-primary">
                  {customerInitials(customer.name)}
                </span>
                {customerName}
                {customer.phone && (
                  <span className="text-[12px] font-normal text-muted-foreground" dir="ltr">
                    {customer.phone}
                  </span>
                )}
                {customer.is_blocked && <Badge tone="destructive">{t("customerAccount.blocked")}</Badge>}
              </span>
            )}
            <Link
              to={`/customers?customer=${customerId}`}
              className="text-[12.5px] font-medium text-primary hover:underline"
            >
              {isAr ? "سجل العميل" : "Customer record"}
            </Link>
          </div>

          {loadError && (
            <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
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
            <div role="status" className="rounded-xl border border-success/30 bg-success/10 px-4 py-3 text-sm text-success">
              {notice}
            </div>
          )}

          {account === undefined && !loadError && (
            <p role="status" className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t("customerAccount.loadingAccount")}
            </p>
          )}

          {account === null && !customerFailed && (
            <section className="rounded-2xl border border-border bg-card p-5 shadow-2xs">
              <Wallet className="h-8 w-8 text-muted-foreground/50" />
              <h2 className="mt-2 text-[15px] font-bold">{t("customerAccount.noAccount.title")}</h2>
              <p className="mt-1 max-w-xl text-[13px] text-muted-foreground">
                {t("customerAccount.noAccount.body")}
              </p>
              {!canManage && (
                <p className="mt-2 text-[13px] font-medium">{t("customerAccount.noAccount.noPermission")}</p>
              )}
            </section>
          )}

          {account && (
            <section
              aria-label={t("customerAccount.balanceLabel")}
              className="rounded-2xl border border-border bg-card p-5 shadow-2xs"
            >
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div>
                  <div className="text-[12px] font-medium text-muted-foreground">
                    {t("customerAccount.balanceLabel")}
                  </div>
                  {balance.kind === "settled" ? (
                    <>
                      <div className="font-display text-[22px] font-bold">{t("customerAccount.balance.settled")}</div>
                      <div className="text-[12px] text-muted-foreground">{t("customerAccount.balance.settledHint")}</div>
                    </>
                  ) : (
                    <>
                      <div
                        className={cn(
                          "font-display text-[28px] font-bold tabular-nums",
                          balance.kind === "owes" ? "text-destructive" : "text-success",
                        )}
                      >
                        {money(balance.cents)}
                      </div>
                      <div className="text-[13px] font-semibold">{t(`customerAccount.balance.${balance.kind}`)}</div>
                    </>
                  )}
                </div>
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[12.5px]">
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

          {account !== undefined && !customerFailed && canManage && (
            <section className="rounded-2xl border border-border bg-card p-5 shadow-2xs">
              <h2 className="text-[15px] font-bold">
                {account ? t("customerAccount.terms.title") : t("customerAccount.terms.openTitle")}
              </h2>
              <form onSubmit={saveTerms} className="mt-3 flex flex-wrap items-end gap-3">
                <label className="block">
                  <span className="text-[12.5px] font-medium text-muted-foreground">
                    {t("customerAccount.terms.limitLabel")}
                  </span>
                  <input
                    value={limitInput}
                    onChange={(e) => setLimitInput(e.target.value)}
                    inputMode="decimal"
                    dir="ltr"
                    placeholder={t("customerAccount.noLimit")}
                    className="mt-1 h-10 w-40 rounded-xl border border-border bg-surface px-3 text-[13.5px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40"
                  />
                </label>
                <label className="block min-w-52 flex-1">
                  <span className="text-[12.5px] font-medium text-muted-foreground">
                    {t("customerAccount.terms.noteLabel")}
                  </span>
                  <input
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    maxLength={255}
                    className="mt-1 h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                  />
                </label>
                <button
                  type="submit"
                  disabled={termsBusy}
                  className="inline-flex h-10 items-center gap-2 rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
                >
                  {termsBusy && <Loader2 className="h-4 w-4 animate-spin" />}
                  {account ? t("customerAccount.terms.save") : t("customerAccount.terms.open")}
                </button>
              </form>
              <p className="mt-2 text-[12px] text-muted-foreground">{t("customerAccount.terms.limitHint")}</p>
              {termsError && (
                <div role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
                  {termsError}
                </div>
              )}
            </section>
          )}

          {account && kinds.length > 0 && (
            <section className="rounded-2xl border border-border bg-card p-5 shadow-2xs">
              <h2 className="text-[15px] font-bold">{t("customerAccount.posting.title")}</h2>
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
                      "min-h-9 rounded-lg px-3 py-1.5 text-[12.5px] font-medium transition-colors",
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
                          "min-h-10 rounded-lg px-3 text-[12.5px] font-medium",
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
                  <span className="text-[12.5px] font-medium text-muted-foreground">
                    {t("customerAccount.amountLabel")}
                  </span>
                  <input
                    value={amountInput}
                    onChange={(e) => setAmountInput(e.target.value)}
                    inputMode="decimal"
                    dir="ltr"
                    className="mt-1 h-10 w-40 rounded-xl border border-border bg-surface px-3 text-[13.5px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40"
                  />
                </label>
                {activeKind === "adjustment" && (
                  <label className="block min-w-52 flex-1">
                    <span className="text-[12.5px] font-medium text-muted-foreground">
                      {t("customerAccount.reasonLabel")}
                    </span>
                    <input
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder={t("customerAccount.reasonPlaceholder")}
                      maxLength={500}
                      className="mt-1 h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                    />
                  </label>
                )}
                <button
                  type="submit"
                  disabled={postingBusy}
                  className="inline-flex h-10 items-center rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
                >
                  {t("customerAccount.review")}
                </button>
              </form>
              {postingError && !confirming && (
                <div role="alert" className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
                  {postingError}
                </div>
              )}
            </section>
          )}

          {account && (
            <section className="rounded-2xl border border-border bg-card shadow-2xs">
              <div className="flex items-center justify-between px-5 py-4">
                <h2 className="text-[15px] font-bold">{t("customerAccount.statement.title")}</h2>
                {statement.length >= STATEMENT_LIMIT && (
                  <span className="text-[11.5px] text-muted-foreground">
                    {t("customerAccount.statement.latest", { n: STATEMENT_LIMIT })}
                  </span>
                )}
              </div>
              {statement.length === 0 ? (
                <p className="px-5 pb-5 text-[13px] text-muted-foreground">
                  {t("customerAccount.statement.empty")}
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {statement.map((entry) => {
                    const amountCents = toCents(entry.amount) ?? 0;
                    const afterCents = toCents(entry.balance_after) ?? 0;
                    // An entry a later reversal cancels, and a reversal
                    // itself, offer no reverse button — the server refuses
                    // both, so the screen must not promise them.
                    const alreadyReversed = statement.some(
                      (row) => row.reverses_entry_id === entry.id,
                    );
                    return (
                      <li key={entry.id} className="flex items-start justify-between gap-3 px-5 py-3">
                        <div className="min-w-0">
                          <div className="text-[13.5px] font-semibold">
                            {ENTRY_LABEL_KEYS[entry.entry_type]
                              ? t(ENTRY_LABEL_KEYS[entry.entry_type])
                              : entry.entry_type}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground">
                            {new Date(entry.created_at).toLocaleString(
                              isAr ? "ar-EG-u-nu-latn" : "en-US",
                              { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" },
                            )}
                            {entry.reason ? ` — ${entry.reason}` : ""}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground">
                            {t("customerAccount.statement.balanceAfter", {
                              balance: balancePhrase(afterCents),
                            })}
                          </div>
                          {alreadyReversed && (
                            <span className="mt-1 inline-block rounded-md bg-surface px-1.5 py-0.5 text-[11px] font-semibold text-muted-foreground">
                              {t("customerAccount.reverse.reversed")}
                            </span>
                          )}
                          {canManage && !alreadyReversed && entry.entry_type !== "reversal" && (
                            <div>
                              <CustomerEntryReverse
                                entry={entry}
                                customerName={customerName}
                                balanceCents={balanceCents}
                                onDone={() => {
                                  setNotice(
                                    t("customerAccount.reverse.done", { name: customerName }),
                                  );
                                  setReloadTick((n) => n + 1);
                                }}
                              />
                            </div>
                          )}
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
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}
        </>
      )}

      {confirming && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/50 backdrop-blur-xs" onClick={() => !postingBusy && setConfirming(null)} />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="customer-account-confirm-title"
            className="relative w-full max-w-md space-y-4 rounded-2xl border border-border bg-card p-6 text-foreground shadow-2xl"
          >
            <h3 id="customer-account-confirm-title" className="font-display text-[17px] font-bold">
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
              <p className="text-[12.5px] text-muted-foreground">
                {t("customerAccount.reasonLabel")}: {reason.trim()}
              </p>
            )}
            {postingError && (
              <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
                {postingError}
              </div>
            )}
            <div className="flex justify-end gap-3">
              <button
                type="button"
                disabled={postingBusy}
                onClick={() => setConfirming(null)}
                className="h-9 rounded-xl border border-border px-4 text-[13px] font-medium hover:bg-surface disabled:opacity-60"
              >
                {t("customerAccount.confirm.cancel")}
              </button>
              <button
                type="button"
                disabled={postingBusy}
                onClick={postConfirmed}
                className="inline-flex h-9 items-center gap-2 rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                {postingBusy && <Loader2 className="h-4 w-4 animate-spin" />}
                {postingBusy ? t("customerAccount.postingBusy") : t("customerAccount.confirm.post")}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
