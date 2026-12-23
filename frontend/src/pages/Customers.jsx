import React, { useEffect, useState } from "react";
import { ArrowUpDown, Inbox, Loader2, MessageCircle, Plus, X } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  DsButton, DsField, DsInput, DsSelect, FilterBar, IconButton, Notice,
  PageHeader, PageState, SearchInput, StatusBadge, Tabs,
} from "@/components/ds";
import "@/components/ds/ds.css";
import { formatCurrency } from "@/lib/dashboardData";
import { api, apiCached, peekCache } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import CustomerDrawer from "@/components/customers/CustomerDrawer";
import { whatsappHref } from "@/lib/phoneLinks";
import { customerInitials, isTopCustomer } from "@/lib/customerIdentity";

// Teal ds identity at cashier (ledger) density, like the products catalog:
// links that act as buttons wear the ds button contract, real buttons are
// DsButton/IconButton, and every colour is a --ds-* token.
const LINK_SECONDARY = "ds-btn ds-btn--secondary";
const CARD = "rounded-[var(--ds-card-radius)] border border-[var(--ds-line)] bg-[var(--ds-surface)] text-[var(--ds-ink)]";
const AVATAR = "grid h-9 w-9 shrink-0 place-items-center rounded-[var(--ds-radius-lg)] bg-[var(--ds-action-soft)] text-[13px] font-bold text-[var(--ds-action-soft-ink)]";
const MUTED = "text-[var(--ds-ink-muted)]";
const FOCUS_LINK = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";

export default function Customers() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [query, setQuery] = useState("");
  const [filterSegment, setFilterSegment] = useState("all"); // all | vip | active | blocked | has_phone
  const [sortBy, setSortBy] = useState("ltv_desc"); // ltv_desc | newest | name_asc
  const [customers, setCustomers] = useState(() => peekCache("/customers?limit=150&segment=all&sort=ltv_desc")?.items ?? null);
  const [summary, setSummary] = useState(() => peekCache("/customers?limit=150&segment=all&sort=ltv_desc")?.summary ?? null);
  const [selected, setSelected] = useState(null);
  const [nextCursor, setNextCursor] = useState(() => peekCache("/customers?limit=150&segment=all&sort=ltv_desc")?.next_cursor ?? null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reloadAttempt, setReloadAttempt] = useState(0);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  // Add-customer form (B12): the page had no way to create a customer at all — the
  // only path was entering name+phone in the POS during a sale. The form posts to
  // the existing POST /customers endpoint (S-01), it invents no new API.
  const [showAddForm, setShowAddForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [savingCustomer, setSavingCustomer] = useState(false);
  const [addError, setAddError] = useState(null);

  // Escape closes the add-customer dialog (unless a save is in flight, same
  // rule as the backdrop click).
  useEffect(() => {
    if (!showAddForm) return undefined;
    const onKey = (event) => { if (event.key === "Escape" && !savingCustomer) setShowAddForm(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [showAddForm, savingCustomer]);

  // Global search deep-links a customer as /customers?customer=<id>: open
  // that customer's drawer (the drawer loads the 360 record by id).
  const customerParam = searchParams.get("customer");
  useEffect(() => {
    if (customerParam) setSelected((prev) => (prev?.id === customerParam ? prev : { id: customerParam }));
  }, [customerParam]);

  async function handleAddCustomer(e) {
    e.preventDefault();
    const name = newName.trim();
    if (!name || savingCustomer) return;
    setSavingCustomer(true);
    setAddError(null);
    try {
      const created = await api("/customers", {
        method: "POST",
        body: {
          name,
          phone: newPhone.trim() || null,
          email: newEmail.trim() || null,
        },
      });
      // Only prepend when the new row belongs in the current view; the
      // summary always refreshes from the server (B-04/B-29).
      const matchesView = !debouncedQuery
        && (filterSegment === "all"
          || (filterSegment === "active" && !created.is_blocked)
          || (filterSegment === "has_phone" && created.phone)
          || (filterSegment === "vip" && isTopCustomer(created.lifetime_value)));
      if (matchesView) setCustomers((prev) => [created, ...(prev || [])]);
      setReloadAttempt((a) => a + 1);
      setShowAddForm(false);
      setNewName("");
      setNewPhone("");
      setNewEmail("");
      setSelected(created);
    } catch (err) {
      // A number another live customer already holds is 409: say so in words
      // instead of the server's bare message.
      setAddError(
        err?.status === 409
          ? (isAr ? "رقم الهاتف هذا مسجل لعميل آخر بالفعل." : "This phone number already belongs to another customer.")
          : (err?.message || (isAr ? "تعذر إضافة العميل." : "Could not add the customer."))
      );
    } finally {
      setSavingCustomer(false);
    }
  }

  // Search is the SERVER's job (GET /customers?search= matches name/phone/
  // email across the whole book). Filtering the first 150 loaded rows
  // locally made every customer past page one unfindable. Debounced, and a
  // superseded answer is dropped via `alive`.
  const [debouncedQuery, setDebouncedQuery] = useState("");
  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQuery(query.trim()), 300);
    return () => window.clearTimeout(id);
  }, [query]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({ limit: "150", segment: filterSegment, sort: sortBy });
    if (debouncedQuery) params.set("search", debouncedQuery);
    // ttlMs 0: always the network answer, but the response warms the cache
    // the next visit seeds from (peekCache above).
    apiCached(`/customers?${params.toString()}`, { ttlMs: 0 })
      .then((response) => {
        if (!alive) return;
        setCustomers(response?.items || []);
        setNextCursor(response?.next_cursor || null);
        if (response?.summary) setSummary(response.summary);
      })
      .catch((e) => alive && setError(e?.message || (isAr ? "تعذر تحميل قائمة العملاء." : "Could not load customers.")))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [reloadAttempt, isAr, debouncedQuery, filterSegment, sortBy]);

  // Handle local customer updates from drawer (e.g. block/unblock)
  function handleCustomerUpdated(updated) {
    setCustomers((prev) =>
      (prev || []).map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
    );
    if (selected?.id === updated.id) {
      setSelected((prev) => ({ ...prev, ...updated }));
    }
  }

  // P1 2026-12-16: no metric cards — counts live on the filter chips
  // themselves and spend totals on one summary line. B-04: the numbers
  // are the SERVER's whole-book aggregates, never
  // sums of the loaded page (and a search does not re-base them).
  const metrics = summary
    ? {
        total: summary.total,
        active: summary.active,
        blocked: summary.blocked,
        totalLtv: Math.round(Number(summary.total_lifetime_value) || 0),
        avgLtv: Math.round(Number(summary.average_lifetime_value) || 0),
        vips: summary.vip,
      }
    : null;
  const filtered = customers || [];

  async function loadMore() {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: "100", cursor: nextCursor, segment: filterSegment, sort: sortBy });
      if (debouncedQuery) params.set("search", debouncedQuery);
      const response = await api(`/customers?${params.toString()}`);
      setCustomers((previous) => [...(previous || []), ...(response?.items || [])]);
      setNextCursor(response?.next_cursor || null);
    } catch (e) {
      setError(e?.message || (isAr ? "تعذر تحميل المزيد من العملاء." : "Could not load more customers."));
    } finally {
      setLoadingMore(false);
    }
  }

  const segments = [
    { id: "all", label: isAr ? "جميع العملاء" : "All", count: metrics?.total },
    { id: "vip", label: isAr ? "كبار العملاء" : "Top customers", count: metrics?.vips },
    { id: "active", label: isAr ? "النشطون" : "Active", count: metrics?.active },
    { id: "blocked", label: isAr ? "المحظورون" : "Blocked", count: metrics?.blocked },
    { id: "has_phone", label: isAr ? "لديهم هاتف مسجل" : "With Phone" },
  ];
  const statusBadge = (customer) => (customer.is_blocked
    ? <StatusBadge tone="danger">{isAr ? "محظور" : "Blocked"}</StatusBadge>
    : <StatusBadge tone="success">{isAr ? "نشط" : "Active"}</StatusBadge>);
  const contactActions = (customer) => {
    const wa = !customer.is_blocked ? whatsappHref(customer.phone) : null;
    return (
      <>
        <DsButton variant="secondary" size="sm" onClick={() => setSelected(customer)}>
          {isAr ? "سجل العميل" : "Customer record"}
        </DsButton>
        {wa && (
          <a
            href={wa}
            target="_blank"
            rel="noreferrer"
            title={isAr ? "محادثة واتساب" : "WhatsApp Chat"}
            aria-label={isAr ? `محادثة واتساب مع ${customer.name}` : `WhatsApp chat with ${customer.name}`}
            className={`ds-btn ds-btn--secondary ds-btn--sm ds-icon-btn ${FOCUS_LINK}`}
          >
            <MessageCircle className="h-4 w-4" aria-hidden />
          </a>
        )}
        <IconButton
          variant="secondary"
          size="sm"
          label={isAr ? `محادثات ${customer.name}` : `${customer.name} conversations`}
          onClick={() => navigate(`/inbox?customer=${customer.id}`)}
        >
          <Inbox className="h-4 w-4" aria-hidden />
        </IconButton>
      </>
    );
  };

  return (
    <div data-density="ledger" className="flex w-full min-w-0 flex-col gap-3 text-[var(--ds-ink)] animate-fade-in">
      <PageHeader
        title={isAr ? "العملاء" : t("customers.title")}
        description={isAr ? "سجل عملاء متجرك المسجلين — مشترياتهم وبيانات تواصلهم في مكان واحد." : t("customers.subtitle")}
        actions={(
          <>
            <Link to="/customers/account" className={LINK_SECONDARY}>
              {isAr ? "حساب العميل (دين/عربون)" : "Customer account (debt/deposit)"}
            </Link>
            <Link to="/customers/merge-review" className={LINK_SECONDARY}>
              {isAr ? "مراجعة دمج الهويات" : "Identity merge review"}
            </Link>
            <DsButton onClick={() => { setAddError(null); setShowAddForm(true); }}>
              <Plus className="h-4 w-4" aria-hidden />
              {isAr ? "إضافة عميل" : "Add Customer"}
            </DsButton>
          </>
        )}
      />

      {/* Toolbar & filters: one FilterBar, segment counts on the tabs. */}
      <div className={`${CARD} space-y-3 p-3`}>
        <FilterBar ariaLabel={isAr ? "بحث العملاء وتصفيتهم" : "Search and filter customers"}>
          <div className="min-w-0 flex-1 basis-56 [&>.ds-search]:w-full">
            <SearchInput
              label={t("customers.search")}
              clearLabel={isAr ? "مسح البحث" : "Clear search"}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onClear={() => setQuery("")}
              placeholder={isAr ? "ابحث بالاسم، رقم الهاتف، أو البريد الإلكتروني…" : t("customers.search")}
            />
          </div>
          <div className="flex min-w-0 flex-1 basis-48 items-center gap-2 sm:flex-none sm:basis-60">
            <ArrowUpDown className={`h-4 w-4 shrink-0 ${MUTED}`} aria-hidden />
            <DsSelect
              aria-label={isAr ? "ترتيب العملاء" : "Sort customers"}
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
            >
              <option value="ltv_desc">{isAr ? "الأعلى إنفاقاً أولاً" : "Highest spenders first"}</option>
              <option value="newest">{isAr ? "الأحدث تسجيلاً" : "Newest"}</option>
              <option value="name_asc">{isAr ? "الترتيب الأبجدي (أ - ي)" : "Name (A - Z)"}</option>
            </DsSelect>
          </div>
        </FilterBar>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Tabs
            ariaLabel={isAr ? "تصفية العملاء" : "Filter customers"}
            value={filterSegment}
            onChange={setFilterSegment}
            items={segments.map((seg) => ({ value: seg.id, label: seg.label, count: seg.count }))}
          />
          <span className={`ms-auto text-[12px] tabular-nums ${MUTED}`}>
            {customers === null ? "" : isAr
              ? `عرض ${filtered.length}${nextCursor ? " (يوجد المزيد)" : ""}${metrics ? ` — إجمالي مشترياتهم ${formatCurrency(metrics.totalLtv)} · متوسط قيمة العميل ${formatCurrency(metrics.avgLtv)}` : ""}`
              : `Showing ${filtered.length}${nextCursor ? " (more available)" : ""}${metrics ? ` — total spent ${formatCurrency(metrics.totalLtv)} · avg per customer ${formatCurrency(metrics.avgLtv)}` : ""}`}
          </span>
        </div>
      </div>

      {/* Reloading keeps the rows on screen and says so (stale, not blank). */}
      {loading && customers !== null && (
        <p role="status" className={`flex items-center gap-2 text-[12px] ${MUTED}`}>
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
          {isAr ? "جارٍ تحديث القائمة…" : "Updating the list…"}
        </p>
      )}

      {error && (
        <Notice
          tone="danger"
          action={{ label: isAr ? "إعادة المحاولة" : "Retry", onClick: () => setReloadAttempt((a) => a + 1) }}
        >
          {error}
        </Notice>
      )}

      <div className={`${CARD} overflow-hidden`} aria-busy={loading || undefined}>
        {/* Cards on mobile — the table would cut contact/status/actions off-screen. */}
        <div className="max-h-[680px] divide-y divide-[var(--ds-line)] overflow-y-auto sm:hidden">
          {filtered.map((customer) => (
            <div key={customer.id} className="space-y-2 px-0 py-3">
              <DsButton
                variant="ghost"
                onClick={() => setSelected(customer)}
                className="h-auto w-full min-w-0 text-start"
              >
                <span className={AVATAR}>{customerInitials(customer.name)}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[14px] font-semibold text-[var(--ds-ink)]" title={customer.name}>
                    <bdi>{customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}</bdi>
                    {isTopCustomer(customer.lifetime_value)
                      ? <span aria-hidden className="text-[var(--ds-warning)]"> ★</span> : null}
                  </span>
                  <span className={`block truncate text-[12px] font-normal ${MUTED}`} dir="ltr">
                    {customer.phone || customer.email || "—"}
                  </span>
                </span>
                <span className="shrink-0 text-end">
                  <span className="block text-[14px] font-bold tabular-nums text-[var(--ds-ink)]">
                    {formatCurrency(Math.round(Number(customer.lifetime_value) || 0))}
                  </span>
                  {statusBadge(customer)}
                </span>
              </DsButton>
              <div className="flex flex-wrap gap-2 ps-[60px]">{contactActions(customer)}</div>
            </div>
          ))}
        </div>
        <div className="hidden overflow-auto sm:block">
          <table className="w-full min-w-[760px] table-fixed text-start">
            <colgroup>
              <col style={{ width: "44px" }} />
              <col style={{ width: "26%" }} />
              <col style={{ width: "20%" }} />
              <col style={{ width: "12%" }} />
              <col style={{ width: "13%" }} />
              <col style={{ width: "22%" }} />
            </colgroup>
            <thead className="sticky top-0 z-10">
              <tr className="border-b border-[var(--ds-line)] bg-[var(--ds-table-head-bg)] text-[12px] text-[var(--ds-table-head-ink)]">
                <th scope="col" className="px-2 py-2 text-center font-semibold">#</th>
                <th scope="col" className="px-3 py-2 text-start font-semibold">{t("customers.col.customer")}</th>
                <th scope="col" className="px-3 py-2 text-start font-semibold">{isAr ? "بيانات التواصل" : "Contact"}</th>
                <th scope="col" className="px-3 py-2 text-end font-semibold">{t("customers.col.ltv")}</th>
                <th scope="col" className="px-3 py-2 text-center font-semibold">{t("customers.col.status")}</th>
                <th scope="col" className="px-3 py-2 text-center font-semibold">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--ds-line)]">
              {customers === null && loading && !error &&
                Array.from({ length: 10 }, (_, i) => (
                  <tr key={`skeleton-${i}`} aria-hidden="true">
                    <td className={`px-2 py-2 text-center text-[12px] tabular-nums ${MUTED}`}>{i + 1}</td>
                    <td className="px-3 py-2"><div className="flex items-center gap-2"><span className="h-9 w-9 animate-pulse rounded-[var(--ds-radius-lg)] bg-[var(--ds-neutral-soft)]" /><span className="h-4 w-32 animate-pulse rounded bg-[var(--ds-neutral-soft)]" /></div></td>
                    <td className="px-3 py-2"><span className="block h-4 w-28 animate-pulse rounded bg-[var(--ds-neutral-soft)]" /></td>
                    <td className="px-3 py-2"><span className="ms-auto block h-4 w-16 animate-pulse rounded bg-[var(--ds-neutral-soft)]" /></td>
                    <td className="px-3 py-2"><span className="mx-auto block h-5 w-14 animate-pulse rounded-full bg-[var(--ds-neutral-soft)]" /></td>
                    <td className="px-3 py-2"><span className="mx-auto block h-8 w-24 animate-pulse rounded bg-[var(--ds-neutral-soft)]" /></td>
                  </tr>
                ))}
              {filtered.map((customer, index) => {
                const ltvVal = Number(customer.lifetime_value || 0);
                const isVipCust = isTopCustomer(ltvVal);
                return (
                  <tr
                    key={customer.id}
                    onClick={() => setSelected(customer)}
                    className="cursor-pointer transition-colors hover:bg-[var(--ds-surface-subtle)] [content-visibility:auto]"
                  >
                    <td className={`px-2 py-2 text-center text-[12px] tabular-nums ${MUTED}`}>{index + 1}</td>
                    <td className="min-w-0 px-0 py-2 text-start">
                      <DsButton
                        variant="ghost"
                        size="sm"
                        onClick={() => setSelected(customer)}
                        className="h-auto w-full min-w-0 text-start"
                      >
                        <span className={AVATAR}>{customerInitials(customer.name)}</span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-2">
                            <span title={customer.name} className="truncate text-[14px] font-semibold text-[var(--ds-ink)]">
                              <bdi>{customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}</bdi>
                            </span>
                            {isVipCust && (
                              <span title={isAr ? "عميل كبير" : "Top customer"} aria-hidden className="shrink-0 text-[12px] text-[var(--ds-warning)]">★</span>
                            )}
                          </span>
                          <span className={`block text-[12px] font-normal ${MUTED}`}>
                            {customer.created_at
                              ? (isAr ? "مسجل منذ " : "Since ") + new Date(customer.created_at).toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US", { day: "numeric", month: "short", year: "numeric" })
                              : ""}
                          </span>
                        </span>
                      </DsButton>
                    </td>
                    <td className="min-w-0 px-3 py-2 text-start" dir="ltr">
                      <div className="truncate text-[13px] font-medium">
                        <bdi>{customer.phone || customer.email || "—"}</bdi>
                      </div>
                      {customer.phone && customer.email && (
                        <div className={`truncate text-[12px] ${MUTED}`}><bdi>{customer.email}</bdi></div>
                      )}
                    </td>
                    <td className="px-3 py-2 text-end text-[14px] font-bold tabular-nums">
                      {formatCurrency(ltvVal)}
                    </td>
                    <td className="px-3 py-2 text-center">{statusBadge(customer)}</td>
                    <td className="px-3 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        {contactActions(customer)}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {customers === null && loading && !error && (
          <span role="status" className="sr-only">{isAr ? "جارٍ تحميل العملاء…" : "Loading customers…"}</span>
        )}

        {customers !== null && filtered.length === 0 && !error && (
          metrics?.total === 0 && !query && filterSegment === "all" ? (
            <PageState
              kind="empty-first"
              title={isAr ? "لا يوجد عملاء مسجلون بعد" : "No customers yet"}
              body={isAr ? "أضف أول عميل، أو هيظهر هنا تلقائياً أول ما يشتري من الكاشير أو يبعت رسالة." : "Add your first customer, or they will appear here after a purchase or a message."}
              action={{
                label: isAr ? "إضافة عميل" : "Add Customer",
                onClick: () => { setAddError(null); setShowAddForm(true); },
              }}
            />
          ) : (
            <PageState
              kind="empty-filtered"
              title={query ? (isAr ? `لا يوجد عملاء يطابقون "${query}"` : t("customers.empty", { q: query })) : (isAr ? "لا يوجد عملاء في هذه الفئة" : t("customers.none"))}
              body={isAr ? "حاول تغيير كلمات البحث أو تصنيف الفلتر أعلاه." : "Try adjusting your search or filters."}
              action={{
                label: isAr ? "عرض كل العملاء" : "Show all customers",
                onClick: () => { setQuery(""); setFilterSegment("all"); },
              }}
            />
          )
        )}

        {nextCursor && customers !== null && (
          <div className="border-t border-[var(--ds-line)] p-3 text-center">
            <DsButton variant="secondary" onClick={loadMore} loading={loadingMore}>
              {isAr ? "تحميل المزيد من العملاء" : t("common.loadMore", "Load more")}
            </DsButton>
          </div>
        )}
      </div>

      {/* Add Customer dialog */}
      {showAddForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => !savingCustomer && setShowAddForm(false)}>
          <div className="absolute inset-0 bg-[var(--ds-overlay)]" />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-customer-title"
            className="relative w-full max-w-md space-y-4 rounded-[var(--ds-dialog-radius)] border border-[var(--ds-line)] bg-[var(--ds-dialog-bg)] p-5 text-[var(--ds-ink)] shadow-[var(--ds-shadow-float)]"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3">
              <h3 id="add-customer-title" className="text-[16px] font-bold">
                {isAr ? "إضافة عميل جديد" : "Add a new customer"}
              </h3>
              <IconButton
                label={isAr ? "إغلاق" : "Close"}
                disabled={savingCustomer}
                onClick={() => setShowAddForm(false)}
              >
                <X className="h-4 w-4" aria-hidden />
              </IconButton>
            </div>

            <form onSubmit={handleAddCustomer} className="space-y-4">
              <DsField label={`${isAr ? "الاسم" : "Name"} *`} htmlFor="add-customer-name">
                <DsInput
                  id="add-customer-name"
                  autoComplete="name"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder={isAr ? "اسم العميل" : "Customer name"}
                  required
                  maxLength={255}
                  autoFocus
                />
              </DsField>
              <DsField label={isAr ? "رقم الهاتف" : "Phone"} htmlFor="add-customer-phone">
                <DsInput
                  id="add-customer-phone"
                  type="tel"
                  inputMode="tel"
                  autoComplete="tel"
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder="01xxxxxxxxx"
                  pattern="[+0-9][0-9 \-]{6,20}"
                  title={isAr ? "رقم هاتف صحيح بالأرقام فقط" : "A valid phone number, digits only"}
                  dir="ltr"
                  maxLength={31}
                />
              </DsField>
              <DsField label={isAr ? "البريد الإلكتروني" : "Email"} htmlFor="add-customer-email">
                <DsInput
                  id="add-customer-email"
                  type="email"
                  autoComplete="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="name@example.com"
                  dir="ltr"
                  maxLength={320}
                />
              </DsField>

              {addError && <Notice tone="danger">{addError}</Notice>}

              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <DsButton
                  variant="secondary"
                  disabled={savingCustomer}
                  onClick={() => setShowAddForm(false)}
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </DsButton>
                <DsButton type="submit" loading={savingCustomer} disabled={!newName.trim()}>
                  {isAr ? "إضافة العميل" : "Add customer"}
                </DsButton>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Customer 360 Drawer */}
      <CustomerDrawer
        key={selected?.id || "none"}
        customer={selected}
        onClose={() => {
          setSelected(null);
          if (searchParams.has("customer")) {
            const next = new URLSearchParams(searchParams);
            next.delete("customer");
            setSearchParams(next, { replace: true });
          }
        }}
        onCustomerUpdated={handleCustomerUpdated}
      />
    </div>
  );
}
