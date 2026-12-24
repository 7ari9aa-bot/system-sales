import React, { useEffect, useRef, useState } from "react";
import {
  Search,
  Loader2,
  Users,
  MessageCircle,
  ArrowUpDown,
  Filter,
  Inbox,
  Plus,
  X,
} from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader, Badge } from "@/components/dashboard/ui";
import { formatCurrency } from "@/lib/dashboardData";
import { api, apiCached, apiUrl, peekCache } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import CustomerDrawer from "@/components/customers/CustomerDrawer";
import { whatsappHref } from "@/lib/phoneLinks";
import { customerInitials, isTopCustomer } from "@/lib/customerIdentity";
import { cn } from "@/lib/utils";
import { useNotificationSounds } from "@/hooks/useNotificationSounds";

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
  const [receivables, setReceivables] = useState(null);
  const [dueList, setDueList] = useState([]);
  const { playFor } = useNotificationSounds();
  const overdueSeenRef = useRef(null);
  useEffect(() => {
    let alive = true;
    Promise.all([
      api("/customer-accounts/receivables/summary").catch(() => null),
      api("/customer-accounts/installments/due?within_days=7").catch(() => []),
    ]).then(([summary, due]) => {
      if (!alive) return;
      setReceivables(summary);
      setDueList(Array.isArray(due) ? due : []);
      const overdue = summary?.overdue_count ?? 0;
      // Sound axis: ring the shared chime (user's sound setting + quiet
      // hours honoured inside playFor) only when overdue grows.
      if (overdueSeenRef.current !== null && overdue > overdueSeenRef.current) {
        playFor({ kind: "customer_installment_overdue" });
      }
      overdueSeenRef.current = overdue;
    });
    return () => { alive = false; };
  }, [reloadAttempt]);

  // Add-customer form (B12): the page had no way to create a customer at all — the
  // only path was entering name+phone in the POS during a sale. The form posts to
  // the existing POST /customers endpoint (S-01), it invents no new API.
  const [showAddForm, setShowAddForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [newPhone, setNewPhone] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [savingCustomer, setSavingCustomer] = useState(false);
  const [addError, setAddError] = useState(null);
  const [importReport, setImportReport] = useState(null);
  const [importContent, setImportContent] = useState("");
  const [importBusy, setImportBusy] = useState(false);
  const [showImport, setShowImport] = useState(false);

  async function handleImportFile(file) {
    if (!file) return;
    const content = await file.text();
    setImportContent(content);
    setImportBusy(true);
    try {
      setImportReport(await api("/customers/import", { method: "POST", body: { content, dry_run: true } }));
    } catch (err) {
      setImportReport({ error: err?.message || (isAr ? "تعذر قراءة الملف" : "Could not read the file") });
    } finally { setImportBusy(false); }
  }

  async function confirmImport() {
    if (!importContent || importBusy) return;
    setImportBusy(true);
    try {
      const report = await api("/customers/import", { method: "POST", body: { content: importContent, dry_run: false } });
      setImportReport(report);
      setImportContent("");
      setReloadAttempt((a) => a + 1);
    } catch (err) {
      setImportReport({ error: err?.message || (isAr ? "تعذر الاستيراد" : "Import failed") });
    } finally { setImportBusy(false); }
  }

  async function handleExport() {
    const params = new URLSearchParams();
    if (filterSegment !== "all") params.set("segment", filterSegment);
    if (debouncedQuery) params.set("search", debouncedQuery);
    // api() is JSON-only; the CSV is fetched with the session cookie and
    // handed to the browser as a file (same pattern as import errors).
    const res = await fetch(apiUrl(`/customers/export.csv?${params.toString()}`), {
      credentials: "include",
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = new Blob(["\ufeff", await res.blob()], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "customers.csv"; a.click();
    URL.revokeObjectURL(url);
  }

  async function handleRestore(customer) {
    try {
      await api(`/customers/${customer.id}/unarchive`, { method: "POST" });
      setReloadAttempt((a) => a + 1);
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر استعادة العميل" : "Could not restore the customer"));
    }
  }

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

  return (
    <div className="flex w-full flex-col gap-3 animate-fade-in">
      <PageHeader
        title={isAr ? "العملاء" : t("customers.title")}
        subtitle={isAr ? "سجل عملاء متجرك المسجلين — مشترياتهم وبيانات تواصلهم في مكان واحد." : t("customers.subtitle")}
        actions={
          <div className="flex items-center gap-2">
            <a
              href="/customers/merge-review"
              className="inline-flex items-center h-9 px-3.5 rounded-xl border border-border bg-warning-soft/60 text-[13px] font-semibold text-foreground hover:bg-surface transition-colors"
            >
              {isAr ? "مراجعة دمج الهويات" : "Identity merge review"}
            </a>
            <button type="button" onClick={() => { setImportReport(null); setShowImport(true); }}
              className="inline-flex h-9 items-center rounded-xl border border-border bg-warning-soft/60 px-3.5 text-[13px] font-semibold hover:bg-surface">
              {isAr ? "استيراد CSV" : "Import CSV"}
            </button>
            <button type="button" onClick={handleExport}
              className="inline-flex h-9 items-center rounded-xl border border-border bg-warning-soft/60 px-3.5 text-[13px] font-semibold hover:bg-surface">
              {isAr ? "تصدير" : "Export"}
            </button>
            <button
              type="button"
              onClick={() => { setAddError(null); setShowAddForm(true); }}
              className="inline-flex items-center gap-3 h-9 px-3.5 rounded-xl bg-primary text-primary-foreground text-[13px] font-semibold hover:opacity-90 transition-opacity"
            >
              <Plus className="h-4 w-4" />
              <span>{isAr ? "إضافة عميل" : "Add Customer"}</span>
            </button>
          </div>
        }
      />

      {receivables && (Number(receivables.total_owed) > 0 || Number(receivables.deposits_held) > 0) && (
        <section aria-label={isAr ? "ملخص التحصيل" : "Receivables summary"}
          className="rounded-2xl border border-border bg-warning-soft/60 px-4 py-3 shadow-2xs">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-[12.5px]">
            <span><span className="text-muted-foreground">{isAr ? "إجمالي الدين " : "Total owed "}</span>
              <strong className="tabular-nums text-destructive">{formatCurrency(Number(receivables.total_owed))}</strong>
              <span className="text-muted-foreground"> ({receivables.debtors} {isAr ? "عميل" : "customers"})</span></span>
            <span><span className="text-muted-foreground">{isAr ? "متأخر " : "Overdue "}</span>
              <strong className="tabular-nums text-destructive">{formatCurrency(Number(receivables.overdue_amount))}</strong>
              <span className="text-muted-foreground"> ({receivables.overdue_count} {isAr ? "قسط" : "installments"})</span></span>
            <span><span className="text-muted-foreground">{isAr ? "مستحق خلال 7 أيام " : "Due in 7 days "}</span>
              <strong className="tabular-nums">{formatCurrency(Number(receivables.due_next_7_days))}</strong></span>
            <span><span className="text-muted-foreground">{isAr ? "عربون محتجَز " : "Deposits held "}</span>
              <strong className="tabular-nums text-success">{formatCurrency(Number(receivables.deposits_held))}</strong></span>
          </div>
          {dueList.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {dueList.slice(0, 8).map((d) => (
                <li key={d.installment_id}>
                  <button type="button" onClick={() => setSelected({ id: d.customer_id, name: d.customer_name })}
                    className={cn("min-h-8 rounded-lg px-2.5 text-[12px] font-medium",
                      d.overdue ? "bg-destructive/10 text-destructive" : "bg-surface text-foreground")}>
                    {d.customer_name} · {formatCurrency(Number(d.remaining))} ·{" "}
                    {d.overdue
                      ? (isAr ? `متأخر ${d.days_overdue} يوم` : `${d.days_overdue}d overdue`)
                      : d.due_date}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Toolbar & Filters */}
      <div className="rounded-2xl border border-border bg-warning-soft/60 p-4 space-y-4 shadow-2xs">
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          {/* Search */}
          <div className="relative flex-1">
            <Search className="absolute start-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label={t("customers.search")}
              placeholder={isAr ? "ابحث بالاسم، رقم الهاتف، أو البريد الإلكتروني…" : t("customers.search")}
              className="h-10 w-full ps-9 pe-9 rounded-xl bg-surface border border-border text-[13px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30"
            />
            {query && (
              <button type="button" onClick={() => setQuery("")} aria-label={isAr ? "مسح البحث" : "Clear search"} className="absolute end-1.5 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-black/5">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          {/* Sort selection */}
          <div className="flex items-center gap-3 shrink-0">
            <ArrowUpDown className="h-4 w-4 text-muted-foreground shrink-0" />
            <select
              aria-label={isAr ? "ترتيب العملاء" : "Sort customers"}
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="h-10 rounded-xl border border-border bg-surface px-3 text-[12.5px] font-medium text-foreground outline-none focus:ring-2 focus:ring-primary/30"
            >
              <option value="ltv_desc">{isAr ? "الأعلى إنفاقاً أولاً" : "Highest spenders first"}</option>
              <option value="newest">{isAr ? "الأحدث تسجيلاً" : "Newest"}</option>
              <option value="name_asc">{isAr ? "الترتيب الأبجدي (أ - ي)" : "Name (A - Z)"}</option>
            </select>
          </div>
        </div>

        {/* Filter Segment Tabs */}
        <div className="flex flex-wrap items-center gap-3 pt-1 border-t border-border/60">
          <span className="text-[12px] text-muted-foreground me-2 font-medium flex items-center gap-1">
            <Filter className="h-3.5 w-3.5" />
            <span>{isAr ? "تصفية:" : "Filter:"}</span>
          </span>
          {[
            { id: "all", label: isAr ? "جميع العملاء" : "All", count: metrics?.total },
            { id: "vip", label: isAr ? "كبار العملاء" : "Top customers", count: metrics?.vips },
            { id: "active", label: isAr ? "النشطون" : "Active", count: metrics?.active },
            { id: "blocked", label: isAr ? "المحظورون" : "Blocked", count: metrics?.blocked },
            { id: "has_phone", label: isAr ? "لديهم هاتف مسجل" : "With Phone" },
            { id: "loyal", label: isAr ? "أوفياء" : "Loyal" },
            { id: "at_risk", label: isAr ? "معرضون للفقد" : "At risk" },
            { id: "lapsed", label: isAr ? "منقطعون" : "Lapsed" },
            { id: "debtors", label: isAr ? "عليهم دين" : "Owe money", count: summary?.debtors },
            { id: "overdue", label: isAr ? "أقساط متأخرة" : "Overdue installments", count: summary?.overdue },
            { id: "deposits", label: isAr ? "لهم عربون" : "Hold deposits" },
            { id: "archived", label: isAr ? "المؤرشفون" : "Archived", count: summary?.archived },
          ].map((seg) => (
            <button
              key={seg.id}
              type="button"
              aria-pressed={filterSegment === seg.id}
              onClick={() => setFilterSegment(seg.id)}
              className={cn(
                "min-h-9 px-3 py-1.5 rounded-lg text-[12px] font-medium transition-colors",
                filterSegment === seg.id
                  ? "bg-primary text-primary-foreground font-semibold"
                  : "bg-surface hover:bg-surface/80 text-muted-foreground hover:text-foreground border border-border/60"
              )}
            >
              {seg.label}
              {seg.count != null ? <span className="ms-1.5 tabular-nums opacity-80">({seg.count})</span> : null}
            </button>
          ))}
          <span className="ms-auto text-[11.5px] text-muted-foreground">
            {customers === null ? "" : isAr
              ? `عرض ${filtered.length}${nextCursor ? " (يوجد المزيد)" : ""}${metrics ? ` — إجمالي مشترياتهم ${formatCurrency(metrics.totalLtv)} · متوسط قيمة العميل ${formatCurrency(metrics.avgLtv)}` : ""}`
              : `Showing ${filtered.length}${nextCursor ? " (more available)" : ""}${metrics ? ` — total spent ${formatCurrency(metrics.totalLtv)} · avg per customer ${formatCurrency(metrics.avgLtv)}` : ""}`}
          </span>
        </div>
      </div>

      {loading && customers !== null && (
        <p role="status" className="flex items-center gap-3 text-[12px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          {isAr ? "جارٍ تحديث القائمة…" : "Updating the list…"}
        </p>
      )}

      {error && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setReloadAttempt((a) => a + 1)}
            className="shrink-0 font-semibold underline hover:opacity-80"
          >
            {isAr ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      )}

      {/* Rich Table */}
      <div className="rounded-2xl bg-warning-soft/60 border border-border overflow-hidden shadow-2xs">
        {/* B-15: cards on mobile — the 760px table cut contact/status/actions off-screen. */}
        <div className="max-h-[680px] divide-y divide-border overflow-y-auto scrollbar-thin sm:hidden">
          {filtered.map((customer) => {
            const wa = !customer.is_blocked ? whatsappHref(customer.phone) : null;
            return (
              <div key={customer.id} className="space-y-4 p-4">
                <button type="button" onClick={() => setSelected(customer)} aria-label={isAr ? `فتح سجل ${customer.name || "العميل"}` : `Open ${customer.name || "customer"}'s profile`} className="flex w-full items-center gap-3 rounded-lg text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-primary/10 text-[13px] font-bold text-primary">{customerInitials(customer.name)}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-semibold" title={customer.name}>{customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}{isTopCustomer(customer.lifetime_value) ? <span className="text-amber-500"> ★</span> : null}</span>
                    <span className="block truncate text-[12px] text-muted-foreground" dir="ltr">{customer.phone || customer.email || "—"}</span>
                  </span>
                  <span className="shrink-0 text-end">
                    <span className="block text-[14px] font-bold tabular-nums">{formatCurrency(Math.round(Number(customer.lifetime_value) || 0))}</span>
                    {customer.is_blocked
                      ? <Badge tone="destructive">{isAr ? "محظور" : "Blocked"}</Badge>
                      : <Badge tone="success">{isAr ? "نشط" : "Active"}</Badge>}
                  </span>
                </button>
                <div className="flex gap-3 ps-[46px]">
                  <button type="button" onClick={() => setSelected(customer)} className="min-h-9 rounded-lg border border-border px-3 text-[12px] font-semibold">{isAr ? "سجل العميل" : "Customer record"}</button>
                  <button type="button" onClick={() => navigate(`/cashier/activity-log?q=${encodeURIComponent(customer.name || "")}`)} className="min-h-9 rounded-lg border border-border px-3 text-[12px] font-semibold">{isAr ? "في سجل العمليات" : "In operations log"}</button>
                  {wa && (
                    <a href={wa} target="_blank" rel="noreferrer" aria-label={isAr ? `محادثة واتساب مع ${customer.name}` : `WhatsApp chat with ${customer.name}`} className="grid h-9 w-9 place-items-center rounded-lg bg-success/10 text-success"><MessageCircle className="h-4 w-4" /></a>
                  )}
                  <button type="button" onClick={() => navigate(`/inbox?customer=${customer.id}`)} aria-label={isAr ? `محادثات ${customer.name}` : `${customer.name} conversations`} className="grid h-9 w-9 place-items-center rounded-lg bg-primary/10 text-primary"><Inbox className="h-4 w-4" /></button>
                </div>
              </div>
            );
          })}
        </div>
        <div className="hidden overflow-auto scrollbar-thin sm:block">
          <table className="w-full min-w-[760px] table-fixed text-left">
            <colgroup>
              <col style={{ width: "44px" }} />
              <col style={{ width: "30%" }} />
              <col style={{ width: "22%" }} />
              <col style={{ width: "15%" }} />
              <col style={{ width: "13%" }} />
              <col style={{ width: "14%" }} />
            </colgroup>
            <thead className="sticky top-0 z-10">
              <tr className="border-b border-border bg-surface text-[11.5px] uppercase tracking-wide text-muted-foreground">
                <th className="font-semibold px-4 py-3.5 text-center">#</th>
                <th className="font-semibold px-5 py-3.5 text-start">{t("customers.col.customer")}</th>
                <th className="font-semibold px-5 py-3.5 text-start">{isAr ? "بيانات التواصل" : "Contact"}</th>
                <th className="font-semibold px-5 py-3.5 text-right">{t("customers.col.ltv")}</th>
                <th className="font-semibold px-5 py-3.5 text-center">{t("customers.col.status")}</th>
                <th className="font-semibold px-5 py-3.5 text-center">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {customers === null && loading && !error &&
                Array.from({ length: 10 }, (_, i) => (
                  <tr key={`skeleton-${i}`} aria-hidden="true">
                    <td className="px-4 py-3.5 text-center text-[12px] tabular-nums text-muted-foreground/60">{i + 1}</td>
                    <td className="px-5 py-3.5"><div className="flex items-center gap-3"><span className="h-10 w-10 animate-pulse rounded-2xl bg-muted" /><span className="h-4 w-32 animate-pulse rounded bg-muted" /></div></td>
                    <td className="px-5 py-3.5"><span className="block h-4 w-28 animate-pulse rounded bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="ms-auto block h-4 w-16 animate-pulse rounded bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="mx-auto block h-5 w-14 animate-pulse rounded-full bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="mx-auto block h-8 w-24 animate-pulse rounded-lg bg-muted" /></td>
                  </tr>
                ))}
              {filtered.map((customer, index) => {
                const ltvVal = Number(customer.lifetime_value || 0);
                const isVipCust = isTopCustomer(ltvVal);
                const isBlockedCust = Boolean(customer.is_blocked);

                return (
                  <tr key={customer.id} onClick={() => setSelected(customer)} className="cursor-pointer hover:bg-surface/50 transition-colors group [content-visibility:auto]">
                    <td className="px-4 py-3.5 text-center text-[12px] tabular-nums text-muted-foreground">{index + 1}</td>
                    {/* Customer Name & Avatar */}
                    <td className="px-5 py-3.5 text-start">
                      <button
                        type="button"
                        onClick={() => setSelected(customer)}
                        aria-label={isAr ? `فتح سجل ${customer.name || "العميل"}` : `Open ${customer.name || "customer"}'s profile`}
                        className="flex items-center gap-3 rounded-lg text-start w-full group/btn focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                      >
                        <span className="h-10 w-10 rounded-2xl bg-primary/10 text-primary grid place-items-center text-[13px] font-bold shrink-0 transition-transform group-hover/btn:scale-105">
                          {customerInitials(customer.name)}
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-3">
                            <span title={customer.name} className="text-[14px] font-semibold text-foreground group-hover/btn:text-primary transition-colors truncate">
                              {customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}
                            </span>
                            {isVipCust && (
                              <span title={isAr ? "عميل كبير" : "Top customer"} className="text-amber-500 shrink-0 text-[11px]">★</span>
                            )}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground mt-0.5">
                            {customer.created_at
                              ? (isAr ? "مسجل منذ " : "Since ") + new Date(customer.created_at).toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US", { day: "numeric", month: "short", year: "numeric" })
                              : ""}
                          </div>
                        </div>
                      </button>
                    </td>

                    {/* Contact */}
                    <td className="px-5 py-3.5 text-start" dir="ltr">
                      <div className="text-[12.5px] font-medium text-foreground truncate">
                        {customer.phone || customer.email || "—"}
                      </div>
                      {customer.phone && customer.email && (
                        <div className="text-[11px] text-muted-foreground truncate">{customer.email}</div>
                      )}
                    </td>

                    {/* LTV */}
                    <td className="px-5 py-3.5 text-right font-display text-[14px] font-bold text-foreground tabular-nums">
                      {formatCurrency(ltvVal)}
                    </td>

                    {/* Status */}
                    <td className="px-5 py-3.5 text-center">
                      {isBlockedCust ? (
                        <Badge tone="destructive">{isAr ? "محظور" : "Blocked"}</Badge>
                      ) : (
                        <Badge tone="success">{isAr ? "نشط" : "Active"}</Badge>
                      )}
                    </td>

                    {/* Actions */}
                    <td className="px-5 py-3.5 text-center" onClick={(e) => e.stopPropagation()}>
                      <div className="flex items-center justify-center gap-3">
                        {filterSegment === "archived" ? (
                          <button type="button" onClick={() => handleRestore(customer)}
                            className="min-h-10 px-2.5 rounded-lg border border-border bg-warning-soft/60 hover:bg-surface text-[11.5px] font-semibold">
                            {isAr ? "استعادة" : "Restore"}
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setSelected(customer)}
                            className="min-h-10 px-2.5 rounded-lg border border-border bg-warning-soft/60 hover:bg-surface text-[11.5px] font-semibold text-foreground transition-colors"
                          >
                            {isAr ? "سجل العميل" : "Customer record"}
                          </button>
                        )}
                        {!customer.is_blocked && whatsappHref(customer.phone) && (
                          <a
                            href={whatsappHref(customer.phone)}
                            target="_blank"
                            rel="noreferrer"
                            title={isAr ? "محادثة واتساب" : "WhatsApp Chat"}
                            aria-label={isAr ? `محادثة واتساب مع ${customer.name}` : `WhatsApp chat with ${customer.name}`}
                            className="h-10 w-10 rounded-lg bg-success/10 hover:bg-success/20 text-success grid place-items-center transition-colors"
                          >
                            <MessageCircle className="h-4 w-4" />
                          </a>
                        )}
                        <button
                          type="button"
                          onClick={() => navigate(`/inbox?customer=${customer.id}`)}
                          title={isAr ? "محادثات هذا العميل" : "This customer's conversations"}
                          aria-label={isAr ? `محادثات ${customer.name}` : `${customer.name} conversations`}
                          className="h-10 w-10 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary grid place-items-center transition-colors"
                        >
                          <Inbox className="h-4 w-4" />
                        </button>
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

        {customers !== null && filtered.length === 0 && (
          <div className="p-4 text-center space-y-4">
            <Users className="h-8 w-8 mx-auto text-muted-foreground/50" />
            {metrics?.total === 0 && !query && filterSegment === "all" ? (
              <>
                <div className="text-[14px] font-semibold text-foreground">
                  {isAr ? "لا يوجد عملاء مسجلون بعد" : "No customers yet"}
                </div>
                <p className="text-[12px] text-muted-foreground">
                  {isAr ? "أضف أول عميل، أو هيظهر هنا تلقائياً أول ما يشتري من الكاشير أو يبعت رسالة." : "Add your first customer, or they will appear here after a purchase or a message."}
                </p>
                <button type="button" onClick={() => { setAddError(null); setShowAddForm(true); }} className="inline-flex min-h-10 items-center gap-3 rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90">
                  <Plus className="h-4 w-4" />
                  {isAr ? "إضافة عميل" : "Add Customer"}
                </button>
              </>
            ) : (
              <>
                <div className="text-[14px] font-semibold text-foreground">
                  {query ? (isAr ? `لا يوجد عملاء يطابقون "${query}"` : t("customers.empty", { q: query })) : (isAr ? "لا يوجد عملاء في هذه الفئة" : t("customers.none"))}
                </div>
                <p className="text-[12px] text-muted-foreground">
                  {isAr ? "حاول تغيير كلمات البحث أو تصنيف الفلتر أعلاه." : "Try adjusting your search or filters."}
                </p>
                <button type="button" onClick={() => { setQuery(""); setFilterSegment("all"); }} className="text-[12.5px] font-medium text-primary hover:underline">
                  {isAr ? "عرض كل العملاء" : "Show all customers"}
                </button>
              </>
            )}
          </div>
        )}

        {nextCursor && customers !== null && (
          <div className="border-t border-border p-4 text-center">
            <button
              type="button"
              onClick={loadMore}
              disabled={loadingMore}
              className="inline-flex items-center gap-3 rounded-xl border border-border px-4 py-2 text-[13px] font-medium hover:bg-surface disabled:opacity-60 transition-colors"
            >
              {loadingMore && <Loader2 className="h-4 w-4 animate-spin" />}
              {isAr ? "تحميل المزيد من العملاء" : t("common.loadMore", "Load more")}
            </button>
          </div>
        )}
      </div>

      {/* Add Customer dialog */}
      {showAddForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => !savingCustomer && setShowAddForm(false)}>
          <div className="absolute inset-0 bg-black/50 backdrop-blur-xs" />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-customer-title"
            className="relative w-full max-w-md rounded-2xl bg-warning-soft/60 border border-border shadow-2xl p-6 space-y-4 text-foreground"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h3 id="add-customer-title" className="font-display text-[17px] font-bold">
                {isAr ? "إضافة عميل جديد" : "Add a new customer"}
              </h3>
              <button
                type="button"
                aria-label={isAr ? "إغلاق" : "Close"}
                disabled={savingCustomer}
                onClick={() => setShowAddForm(false)}
                className="h-8 w-8 grid place-items-center rounded-lg hover:bg-surface text-muted-foreground hover:text-foreground transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleAddCustomer} className="space-y-4">
              <label className="block space-y-4">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "الاسم" : "Name"} *
                </span>
                <input
                  autoComplete="name"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder={isAr ? "اسم العميل" : "Customer name"}
                  required
                  maxLength={255}
                  autoFocus
                  className="w-full h-10 rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block space-y-4">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "رقم الهاتف" : "Phone"}
                </span>
                <input
                  type="tel"
                  inputMode="tel"
                  autoComplete="tel"
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder={isAr ? "01xxxxxxxxx" : "01xxxxxxxxx"}
                  pattern="[+0-9][0-9 \-]{6,20}"
                  title={isAr ? "رقم هاتف صحيح بالأرقام فقط" : "A valid phone number, digits only"}
                  dir="ltr"
                  maxLength={31}
                  className="w-full h-10 rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block space-y-4">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "البريد الإلكتروني" : "Email"}
                </span>
                <input
                  type="email"
                  autoComplete="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="name@example.com"
                  dir="ltr"
                  maxLength={320}
                  className="w-full h-10 rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>

              {addError && (
                <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
                  {addError}
                </div>
              )}

              <div className="flex justify-end gap-3 pt-1">
                <button
                  type="button"
                  disabled={savingCustomer}
                  onClick={() => setShowAddForm(false)}
                  className="h-9 px-4 rounded-xl border border-border text-[13px] font-medium hover:bg-surface disabled:opacity-60 transition-colors"
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button
                  type="submit"
                  disabled={savingCustomer || !newName.trim()}
                  className="inline-flex items-center gap-3 h-9 px-4 rounded-xl bg-primary text-primary-foreground text-[13px] font-semibold hover:opacity-90 disabled:opacity-50 transition-opacity"
                >
                  {savingCustomer && <Loader2 className="h-4 w-4 animate-spin" />}
                  {isAr ? "إضافة العميل" : "Add customer"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {showImport && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => !importBusy && setShowImport(false)}>
          <div className="absolute inset-0 bg-black/50 backdrop-blur-xs" />
          <section role="dialog" aria-modal="true" aria-labelledby="import-customers-title"
            className="relative w-full max-w-md space-y-3 rounded-2xl border border-border bg-warning-soft/60 p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}>
            <h3 id="import-customers-title" className="font-display text-[16px] font-bold">
              {isAr ? "استيراد عملاء من CSV" : "Import customers from CSV"}
            </h3>
            <p className="text-[12.5px] text-muted-foreground">
              {isAr
                ? "الأعمدة: name, phone, email, tags (أو الاسم، الهاتف، البريد، وسوم). سنعاين أولاً ونخبرك بالمكرر والخاطئ قبل كتابة أي شيء."
                : "Columns: name, phone, email, tags. We preview first and report duplicates and bad rows before writing anything."}
            </p>
            <input type="file" accept=".csv,text/csv" aria-label={isAr ? "ملف CSV" : "CSV file"}
              onChange={(e) => handleImportFile(e.target.files?.[0])}
              className="w-full text-[13px]" />
            {importBusy && <p role="status" className="text-[12.5px] text-muted-foreground">{isAr ? "جارٍ المعالجة…" : "Working…"}</p>}
            {importReport?.error && <p role="alert" className="text-[12.5px] text-destructive">{importReport.error}</p>}
            {importReport && !importReport.error && (
              <div role="status" className="rounded-xl bg-surface px-3 py-2 text-[12.5px]">
                {isAr
                  ? `إجمالي ${importReport.total} · هيتضاف ${importReport.created} · مكرر ${importReport.duplicates} · أخطاء ${importReport.errors.length}`
                  : `Total ${importReport.total} · to add ${importReport.created} · duplicates ${importReport.duplicates} · errors ${importReport.errors.length}`}
                {importReport.errors.slice(0, 5).map((e) => (
                  <div key={e.line} className="text-destructive">
                    {isAr ? `سطر ${e.line}: ${e.reason}` : `Line ${e.line}: ${e.reason}`}
                  </div>
                ))}
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button type="button" disabled={importBusy} onClick={() => setShowImport(false)}
                className="h-9 rounded-xl border border-border px-4 text-[13px] font-medium hover:bg-surface disabled:opacity-50">
                {isAr ? "إغلاق" : "Close"}
              </button>
              {importContent && importReport && !importReport.error && (
                <button type="button" disabled={importBusy || importReport.created === 0} onClick={confirmImport}
                  className="h-9 rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
                  {isAr ? `استيراد ${importReport.created}` : `Import ${importReport.created}`}
                </button>
              )}
            </div>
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
