import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2 } from "lucide-react";
import {
  Card, DsButton, DsField, DsInput, Notice, PageHeader, PageState,
  ProductDialog, SearchInput, StatusBadge, Tabs,
} from "@/components/ds";
import "@/components/ds/ds.css";
import { formatCurrency } from "@/lib/regional";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { createIntentKeys } from "@/lib/intentKeys";
import { customerInitials } from "@/lib/customerIdentity";
import { cn } from "@/lib/utils";

// Teal ds identity at cashier (ledger) density, like the products
// catalog. Money logic below is untouched: this only re-skins the
// surface onto DsButton/Tabs/SearchInput/Notice/PageState tokens.
const MUTED = "text-[var(--ds-ink-muted)]";
const AVATAR = "grid h-9 w-9 shrink-0 place-items-center rounded-[var(--ds-radius-lg)] bg-[var(--ds-action-soft)] text-[12px] font-bold text-[var(--ds-action-soft-ink)]";
const FOCUS_LINK = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";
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
    <div data-density="ledger" className="flex w-full min-w-0 flex-col gap-3 text-[var(--ds-ink)] animate-fade-in">
      <PageHeader title={t("customerAccount.title")} description={t("customerAccount.subtitle")} />

      {!customerId && (
        <Card className="min-w-0">
          <div className="[&>.ds-search]:w-full">
            <SearchInput
              label={t("customerAccount.searchLabel")}
              clearLabel={isAr ? "مسح البحث" : "Clear search"}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onClear={() => setQuery("")}
              placeholder={t("customerAccount.searchPlaceholder")}
            />
          </div>

          {searchError && (
            <div className="mt-3"><Notice tone="danger">{searchError}</Notice></div>
          )}
          {searching && results !== null && (
            <p role="status" className={`mt-3 flex items-center gap-2 text-[12px] ${MUTED}`}>
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
              {t("customerAccount.searching")}
            </p>
          )}
          {searching && results === null && !searchError && (
            <PageState kind="loading" title={t("customerAccount.searching")} />
          )}
          {!searching && results !== null && results.length === 0 && !searchError && (
            <PageState
              kind={debouncedQuery ? "empty-filtered" : "empty-first"}
              title={debouncedQuery
                ? t("customerAccount.noResults", { q: debouncedQuery })
                : t("customerAccount.pickFirst")}
              action={debouncedQuery
                ? { label: isAr ? "مسح البحث" : "Clear search", onClick: () => setQuery("") }
                : undefined}
            />
          )}
          {results !== null && results.length > 0 && (
            <>
              <p className={`mt-3 text-[12px] ${MUTED}`}>{t("customerAccount.pickFirst")}</p>
              <ul className="-mx-4 mt-2 divide-y divide-[var(--ds-line)]">
                {results.map((row) => (
                  <li key={row.id}>
                    <DsButton
                      variant="ghost"
                      onClick={() => setSearchParams({ customer: row.id })}
                      className="h-auto w-full min-w-0 text-start"
                    >
                      <span className={AVATAR}>{customerInitials(row.name)}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[14px] font-semibold text-[var(--ds-ink)]" title={row.name}>
                          <bdi>{row.name || (isAr ? "عميل بدون اسم" : "Unnamed")}</bdi>
                        </span>
                        <span className={`block truncate text-[12px] font-normal ${MUTED}`} dir="ltr">
                          <bdi>{row.phone || row.email || "—"}</bdi>
                        </span>
                      </span>
                      {row.is_blocked && <StatusBadge tone="danger">{t("customerAccount.blocked")}</StatusBadge>}
                    </DsButton>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      )}

      {customerId && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <DsButton variant="secondary" onClick={() => setSearchParams({})}>
              {t("customerAccount.changeCustomer")}
            </DsButton>
            {customer && (
              <span className="flex min-w-0 flex-wrap items-center gap-2 text-[14px] font-semibold">
                <span className={AVATAR}>{customerInitials(customer.name)}</span>
                <span className="min-w-0 truncate" title={customerName}><bdi>{customerName}</bdi></span>
                {customer.phone && (
                  <span className={`text-[12px] font-normal ${MUTED}`} dir="ltr">
                    <bdi>{customer.phone}</bdi>
                  </span>
                )}
                {customer.is_blocked && <StatusBadge tone="danger">{t("customerAccount.blocked")}</StatusBadge>}
              </span>
            )}
            <Link
              to={`/customers?customer=${customerId}`}
              className={`ds-btn ds-btn--ghost ${FOCUS_LINK}`}
            >
              {isAr ? "سجل العميل" : "Customer record"}
            </Link>
          </div>

          {loadError && (
            <Notice
              tone="danger"
              action={{ label: t("customerAccount.retry"), onClick: () => setReloadTick((n) => n + 1) }}
            >
              {loadError}
            </Notice>
          )}
          {notice && <Notice tone="success">{notice}</Notice>}

          {account === undefined && !loadError && (
            <Card className="min-w-0">
              <PageState kind="loading" title={t("customerAccount.loadingAccount")} />
            </Card>
          )}

          {account === null && !customerFailed && (
            <Card className="min-w-0">
              <PageState
                kind="empty-first"
                title={t("customerAccount.noAccount.title")}
                body={canManage
                  ? t("customerAccount.noAccount.body")
                  : `${t("customerAccount.noAccount.body")} ${t("customerAccount.noAccount.noPermission")}`}
              />
            </Card>
          )}

          {account && (
            <Card aria-label={t("customerAccount.balanceLabel")} className="min-w-0">
              {/* Stacks on narrow screens; the dl is min-w-0 with wrapping
                  values so a long note / large limit can never clip the
                  card (the old flex-wrap + grid-cols-2 had no min-w-0). */}
              <div className="flex min-w-0 flex-col gap-4 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
                <div className="min-w-0">
                  <div className={`text-[12px] font-medium ${MUTED}`}>
                    {t("customerAccount.balanceLabel")}
                  </div>
                  {balance.kind === "settled" ? (
                    <>
                      <div className="text-[22px] font-bold">{t("customerAccount.balance.settled")}</div>
                      <div className={`text-[12px] ${MUTED}`}>{t("customerAccount.balance.settledHint")}</div>
                    </>
                  ) : (
                    <>
                      <div
                        className={cn(
                          "text-[28px] font-bold tabular-nums [overflow-wrap:anywhere]",
                          balance.kind === "owes" ? "text-[var(--ds-danger)]" : "text-[var(--ds-success)]",
                        )}
                      >
                        {money(balance.cents)}
                      </div>
                      <div className="text-[13px] font-semibold">{t(`customerAccount.balance.${balance.kind}`)}</div>
                    </>
                  )}
                </div>
                <dl className="grid w-full min-w-0 grid-cols-[minmax(0,1fr)_minmax(0,auto)] gap-x-6 gap-y-1 text-[13px] sm:w-auto sm:min-w-64 sm:max-w-md sm:flex-1">
                  <dt className={`min-w-0 break-words ${MUTED}`}>{t("customerAccount.creditLimit")}</dt>
                  <dd className="min-w-0 break-words text-end font-semibold tabular-nums">
                    {account.credit_limit != null ? money(toCents(account.credit_limit) ?? 0) : t("customerAccount.noLimit")}
                  </dd>
                  {account.available_credit != null && (
                    <>
                      <dt className={`min-w-0 break-words ${MUTED}`}>{t("customerAccount.availableCredit")}</dt>
                      <dd className="min-w-0 break-words text-end font-semibold tabular-nums">
                        {money(toCents(account.available_credit) ?? 0)}
                      </dd>
                    </>
                  )}
                  {account.note && (
                    <>
                      <dt className={`min-w-0 break-words ${MUTED}`}>{t("customerAccount.note")}</dt>
                      <dd className="min-w-0 text-end font-medium [overflow-wrap:anywhere]">{account.note}</dd>
                    </>
                  )}
                </dl>
              </div>
            </Card>
          )}

          {account !== undefined && !customerFailed && canManage && (
            <Card className="min-w-0">
              <h2 className="text-[15px] font-bold">
                {account ? t("customerAccount.terms.title") : t("customerAccount.terms.openTitle")}
              </h2>
              <form onSubmit={saveTerms} className="mt-3 flex flex-wrap items-end gap-3">
                <div className="w-40 max-w-full">
                  <DsField label={t("customerAccount.terms.limitLabel")} htmlFor="customer-account-limit">
                    <DsInput
                      id="customer-account-limit"
                      value={limitInput}
                      onChange={(e) => setLimitInput(e.target.value)}
                      inputMode="decimal"
                      dir="ltr"
                      placeholder={t("customerAccount.noLimit")}
                      className="tabular-nums"
                    />
                  </DsField>
                </div>
                <div className="min-w-52 flex-1">
                  <DsField label={t("customerAccount.terms.noteLabel")} htmlFor="customer-account-note">
                    <DsInput
                      id="customer-account-note"
                      value={noteInput}
                      onChange={(e) => setNoteInput(e.target.value)}
                      maxLength={255}
                    />
                  </DsField>
                </div>
                <DsButton type="submit" loading={termsBusy}>
                  {account ? t("customerAccount.terms.save") : t("customerAccount.terms.open")}
                </DsButton>
              </form>
              <p className={`mt-2 text-[12px] ${MUTED}`}>{t("customerAccount.terms.limitHint")}</p>
              {termsError && (
                <div className="mt-3"><Notice tone="danger">{termsError}</Notice></div>
              )}
            </Card>
          )}

          {account && kinds.length > 0 && (
            <Card className="min-w-0">
              <h2 className="text-[15px] font-bold">{t("customerAccount.posting.title")}</h2>
              <div className="mt-3">
                <Tabs
                  ariaLabel={t("customerAccount.posting.title")}
                  value={activeKind}
                  onChange={(k) => {
                    setKind(k);
                    setPostingError(null);
                  }}
                  items={kinds.map((k) => ({ value: k, label: t(`customerAccount.kind.${k}`) }))}
                />
              </div>
              <p className={`mt-2 text-[12px] ${MUTED}`}>
                {t(`customerAccount.kind.${activeKind}Hint`)}
              </p>
              <form onSubmit={reviewPosting} className="mt-3 flex flex-wrap items-end gap-3">
                {activeKind === "adjustment" && (
                  <div className="flex flex-wrap gap-2" role="group" aria-label={t("customerAccount.kind.adjustment")}>
                    {["raise", "lower"].map((d) => (
                      <DsButton
                        key={d}
                        variant={direction === d ? "primary" : "secondary"}
                        aria-pressed={direction === d}
                        onClick={() => setDirection(d)}
                      >
                        {t(`customerAccount.direction.${d}`)}
                      </DsButton>
                    ))}
                  </div>
                )}
                <div className="w-40 max-w-full">
                  <DsField label={t("customerAccount.amountLabel")} htmlFor="customer-account-amount">
                    <DsInput
                      id="customer-account-amount"
                      value={amountInput}
                      onChange={(e) => setAmountInput(e.target.value)}
                      inputMode="decimal"
                      dir="ltr"
                      className="tabular-nums"
                    />
                  </DsField>
                </div>
                {activeKind === "adjustment" && (
                  <div className="min-w-52 flex-1">
                    <DsField label={t("customerAccount.reasonLabel")} htmlFor="customer-account-reason">
                      <DsInput
                        id="customer-account-reason"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder={t("customerAccount.reasonPlaceholder")}
                        maxLength={500}
                      />
                    </DsField>
                  </div>
                )}
                <DsButton type="submit" disabled={postingBusy}>
                  {t("customerAccount.review")}
                </DsButton>
              </form>
              {postingError && !confirming && (
                <div className="mt-3"><Notice tone="danger">{postingError}</Notice></div>
              )}
            </Card>
          )}

          {account && (
            <Card className="min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[15px] font-bold">{t("customerAccount.statement.title")}</h2>
                {statement.length >= STATEMENT_LIMIT && (
                  <span className={`text-[12px] ${MUTED}`}>
                    {t("customerAccount.statement.latest", { n: STATEMENT_LIMIT })}
                  </span>
                )}
              </div>
              {statement.length === 0 ? (
                <p className={`mt-2 text-[13px] ${MUTED}`}>
                  {t("customerAccount.statement.empty")}
                </p>
              ) : (
                <ul className="mt-2 divide-y divide-[var(--ds-line)]">
                  {statement.map((entry) => {
                    const amountCents = toCents(entry.amount) ?? 0;
                    const afterCents = toCents(entry.balance_after) ?? 0;
                    return (
                      <li key={entry.id} className="flex min-w-0 items-start justify-between gap-3 py-3">
                        <div className="min-w-0">
                          <div className="text-[14px] font-semibold">
                            {ENTRY_LABEL_KEYS[entry.entry_type]
                              ? t(ENTRY_LABEL_KEYS[entry.entry_type])
                              : entry.entry_type}
                          </div>
                          <div className={`text-[12px] [overflow-wrap:anywhere] ${MUTED}`}>
                            {new Date(entry.created_at).toLocaleString(
                              isAr ? "ar-EG-u-nu-latn" : "en-US",
                              { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" },
                            )}
                            {entry.reason ? ` — ${entry.reason}` : ""}
                          </div>
                          <div className={`text-[12px] ${MUTED}`}>
                            {t("customerAccount.statement.balanceAfter", {
                              balance: balancePhrase(afterCents),
                            })}
                          </div>
                        </div>
                        <div
                          className={cn(
                            "shrink-0 text-[14px] font-bold tabular-nums",
                            amountCents > 0 ? "text-[var(--ds-danger)]" : "text-[var(--ds-success)]",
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
            </Card>
          )}
        </>
      )}

      {confirming && (
        <ProductDialog
          open
          title={t("customerAccount.confirm.title")}
          body={(
            <div className="space-y-3">
              <p className="text-[14px] leading-relaxed text-[var(--ds-ink)]">
                {t("customerAccount.confirm.body", {
                  action: t(`customerAccount.kind.${confirming.kind}`),
                  amount: money(confirming.amountCents),
                  name: customerName,
                  before: balancePhrase(balanceCents),
                  after: balancePhrase(balanceCents + confirming.effectCents),
                })}
              </p>
              {confirming.kind === "adjustment" && reason.trim() && (
                <p className={`text-[13px] [overflow-wrap:anywhere] ${MUTED}`}>
                  {t("customerAccount.reasonLabel")}: {reason.trim()}
                </p>
              )}
              {postingError && <Notice tone="danger">{postingError}</Notice>}
            </div>
          )}
          confirmLabel={postingBusy ? t("customerAccount.postingBusy") : t("customerAccount.confirm.post")}
          cancelLabel={t("customerAccount.confirm.cancel")}
          busy={postingBusy}
          onConfirm={postConfirmed}
          onCancel={() => { if (!postingBusy) setConfirming(null); }}
        />
      )}
    </div>
  );
}
