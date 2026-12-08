import React, { useEffect, useMemo, useState } from "react";
import {
  Search,
  Loader2,
  Users,
  Sparkles,
  TrendingUp,
  CreditCard,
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
import { api, apiCached, peekCache } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import CustomerDrawer from "@/components/customers/CustomerDrawer";
import { cn } from "@/lib/utils";

export default function Customers() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [query, setQuery] = useState("");
  const [filterSegment, setFilterSegment] = useState("all"); // all | vip | active | blocked | has_phone
  const [sortBy, setSortBy] = useState("ltv_desc"); // ltv_desc | newest | name_asc
  const [customers, setCustomers] = useState(() => peekCache("/customers?limit=150")?.items ?? null);
  const [selected, setSelected] = useState(null);
  const [nextCursor, setNextCursor] = useState(() => peekCache("/customers?limit=150")?.next_cursor ?? null);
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
      setCustomers((prev) => [created, ...(prev || [])]);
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
    const params = new URLSearchParams({ limit: "150" });
    if (debouncedQuery) params.set("search", debouncedQuery);
    // ttlMs 0: always the network answer, but the response warms the cache
    // the next visit seeds from (peekCache above).
    apiCached(`/customers?${params.toString()}`, { ttlMs: 0 })
      .then((response) => {
        if (!alive) return;
        setCustomers(response?.items || []);
        setNextCursor(response?.next_cursor || null);
      })
      .catch((e) => alive && setError(e?.message || (isAr ? "تعذر تحميل قائمة العملاء." : "Could not load customers.")))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [reloadAttempt, isAr, debouncedQuery]);

  // Handle local customer updates from drawer (e.g. block/unblock)
  function handleCustomerUpdated(updated) {
    setCustomers((prev) =>
      (prev || []).map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
    );
    if (selected?.id === updated.id) {
      setSelected((prev) => ({ ...prev, ...updated }));
    }
  }

  const statsPending = customers === null && !error;
  const statsUnknown = customers === null && Boolean(error);
  const statValue = (value) =>
    statsPending ? (
      <span role="status" aria-label={isAr ? "جارٍ تحميل إحصائيات العملاء" : "Loading customer stats"} className="block h-6 w-16 animate-pulse rounded-md bg-muted" />
    ) : statsUnknown ? "—" : value;

  // Summary Metrics
  const metrics = useMemo(() => {
    const list = customers || [];
    const total = list.length;
    const active = list.filter((c) => !c.is_blocked).length;
    const blocked = list.filter((c) => c.is_blocked).length;
    const totalLtv = list.reduce((sum, c) => sum + (Number(c.lifetime_value) || 0), 0);
    const avgLtv = total > 0 ? totalLtv / total : 0;
    const vips = list.filter((c) => (Number(c.lifetime_value) || 0) >= 1000).length;
    return { total, active, blocked, totalLtv, avgLtv, vips };
  }, [customers]);

  // Filtered and Sorted list
  const filtered = useMemo(() => {
    // The search term already ran on the server; segment + sort below work
    // on the returned page.
    let list = customers || [];

    if (filterSegment === "vip") {
      list = list.filter((c) => (Number(c.lifetime_value) || 0) >= 1000);
    } else if (filterSegment === "active") {
      list = list.filter((c) => !c.is_blocked);
    } else if (filterSegment === "blocked") {
      list = list.filter((c) => c.is_blocked);
    } else if (filterSegment === "has_phone") {
      list = list.filter((c) => Boolean(c.phone));
    }

    // Sort
    return [...list].sort((a, b) => {
      if (sortBy === "ltv_desc") {
        return (Number(b.lifetime_value) || 0) - (Number(a.lifetime_value) || 0);
      }
      if (sortBy === "newest") {
        return new Date(b.created_at || 0) - new Date(a.created_at || 0);
      }
      if (sortBy === "name_asc") {
        return String(a.name || "").localeCompare(String(b.name || ""));
      }
      return 0;
    });
  }, [customers, filterSegment, sortBy]);

  async function loadMore() {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const params = new URLSearchParams({ limit: "100", cursor: nextCursor });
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
    <div className="space-y-6 animate-fade-in">
      <PageHeader
        title={isAr ? "العملاء" : t("customers.title")}
        subtitle={isAr ? "سجل شامل لكل من تواصل واشترى من متجرك عبر الكاشير والقنوات." : t("customers.subtitle")}
        actions={
          <button
            type="button"
            onClick={() => { setAddError(null); setShowAddForm(true); }}
            className="inline-flex items-center gap-1.5 h-9 px-3.5 rounded-xl bg-primary text-primary-foreground text-[13px] font-semibold hover:opacity-90 transition-opacity"
          >
            <Plus className="h-4 w-4" />
            <span>{isAr ? "إضافة عميل" : "Add Customer"}</span>
          </button>
        }
      />

      {/* Top Rich Metric Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="rounded-2xl border border-border bg-card p-4 flex items-center gap-3.5 shadow-2xs">
          <span className="h-11 w-11 rounded-xl bg-primary/10 text-primary grid place-items-center shrink-0">
            <Users className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <div className="text-[12px] text-muted-foreground">{isAr ? "إجمالي العملاء" : "Total Customers"}</div>
            <div className="font-display text-[22px] font-bold text-foreground tabular-nums mt-0.5">
              {statValue(<>{metrics.total}{nextCursor ? "+" : ""}</>)}
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-border bg-card p-4 flex items-center gap-3.5 shadow-2xs">
          <span className="h-11 w-11 rounded-xl bg-amber-500/15 text-amber-600 grid place-items-center shrink-0">
            <Sparkles className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <div className="text-[12px] text-muted-foreground">{isAr ? "كبار العملاء" : "Top customers"}</div>
            <div className="font-display text-[22px] font-bold text-foreground tabular-nums mt-0.5">
              {statValue(metrics.vips)}
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-border bg-card p-4 flex items-center gap-3.5 shadow-2xs">
          <span className="h-11 w-11 rounded-xl bg-emerald-500/15 text-emerald-600 grid place-items-center shrink-0">
            <TrendingUp className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <div className="text-[12px] text-muted-foreground">{isAr ? "إجمالي مشترياتهم" : "Total spent"}</div>
            <div className="font-display text-[20px] font-bold text-foreground tabular-nums mt-0.5">
              {statValue(formatCurrency(metrics.totalLtv))}
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-border bg-card p-4 flex items-center gap-3.5 shadow-2xs">
          <span className="h-11 w-11 rounded-xl bg-blue-500/15 text-blue-600 grid place-items-center shrink-0">
            <CreditCard className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <div className="text-[12px] text-muted-foreground">{isAr ? "متوسط قيمة العميل" : "Avg spent"}</div>
            <div className="font-display text-[20px] font-bold text-foreground tabular-nums mt-0.5">
              {statValue(formatCurrency(metrics.avgLtv))}
            </div>
          </div>
        </div>
      </div>

      {/* Toolbar & Filters */}
      <div className="rounded-2xl border border-border bg-card p-4 space-y-3 shadow-2xs">
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          {/* Search */}
          <div className="relative flex-1 max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label={t("customers.search")}
              placeholder={isAr ? "ابحث بالاسم، رقم الهاتف، أو البريد الإلكتروني…" : t("customers.search")}
              className="h-9 w-full pl-9 pr-3 rounded-xl bg-surface border border-border text-[13px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30"
            />
          </div>

          {/* Sort selection */}
          <div className="flex items-center gap-2 shrink-0">
            <ArrowUpDown className="h-4 w-4 text-muted-foreground shrink-0" />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="h-9 rounded-xl border border-border bg-surface px-3 text-[12.5px] font-medium text-foreground outline-none focus:ring-2 focus:ring-primary/30"
            >
              <option value="ltv_desc">{isAr ? "الأعلى إنفاقاً أولاً" : "Highest spenders first"}</option>
              <option value="newest">{isAr ? "الأحدث تسجيلاً" : "Newest"}</option>
              <option value="name_asc">{isAr ? "الترتيب الأبجدي (أ - ي)" : "Name (A - Z)"}</option>
            </select>
          </div>
        </div>

        {/* Filter Segment Tabs */}
        <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-border/60">
          <span className="text-[12px] text-muted-foreground me-2 font-medium flex items-center gap-1">
            <Filter className="h-3.5 w-3.5" />
            <span>{isAr ? "تصفية:" : "Filter:"}</span>
          </span>
          {[
            { id: "all", label: isAr ? "جميع العملاء" : "All" },
            { id: "vip", label: isAr ? "⭐ كبار العملاء" : "⭐ Top customers" },
            { id: "active", label: isAr ? "النشطين" : "Active" },
            { id: "blocked", label: isAr ? "المحظورين" : "Blocked" },
            { id: "has_phone", label: isAr ? "لديهم هاتف مسجل" : "With Phone" },
          ].map((seg) => (
            <button
              key={seg.id}
              type="button"
              onClick={() => setFilterSegment(seg.id)}
              className={cn(
                "px-3 py-1 rounded-lg text-[12px] font-medium transition-colors",
                filterSegment === seg.id
                  ? "bg-primary text-primary-foreground font-semibold"
                  : "bg-surface hover:bg-surface/80 text-muted-foreground hover:text-foreground border border-border/60"
              )}
            >
              {seg.label}
            </button>
          ))}
          <span className="ms-auto text-[11.5px] text-muted-foreground">
            {customers === null ? "" : isAr ? `عرض ${filtered.length} من أصل ${metrics.total}${nextCursor ? "+" : ""}` : `Showing ${filtered.length} of ${metrics.total}${nextCursor ? "+" : ""}`}
          </span>
        </div>
      </div>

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
      <div className="rounded-2xl bg-card border border-border overflow-hidden shadow-2xs">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] table-fixed text-left">
            <colgroup>
              <col style={{ width: "32%" }} />
              <col style={{ width: "24%" }} />
              <col style={{ width: "16%" }} />
              <col style={{ width: "14%" }} />
              <col style={{ width: "14%" }} />
            </colgroup>
            <thead>
              <tr className="border-b border-border bg-surface/40 text-[11.5px] uppercase tracking-wide text-muted-foreground">
                <th className="font-semibold px-5 py-3.5 text-start">{t("customers.col.customer")}</th>
                <th className="font-semibold px-5 py-3.5 text-start">{isAr ? "بيانات التواصل" : "Contact"}</th>
                <th className="font-semibold px-5 py-3.5 text-right">{t("customers.col.ltv")}</th>
                <th className="font-semibold px-5 py-3.5 text-center">{t("customers.col.status")}</th>
                <th className="font-semibold px-5 py-3.5 text-center">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {customers === null && loading && !error &&
                Array.from({ length: 6 }, (_, i) => (
                  <tr key={`skeleton-${i}`} aria-hidden="true">
                    <td className="px-5 py-3.5"><div className="flex items-center gap-3"><span className="h-10 w-10 animate-pulse rounded-2xl bg-muted" /><span className="h-4 w-32 animate-pulse rounded bg-muted" /></div></td>
                    <td className="px-5 py-3.5"><span className="block h-4 w-28 animate-pulse rounded bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="ms-auto block h-4 w-16 animate-pulse rounded bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="mx-auto block h-5 w-14 animate-pulse rounded-full bg-muted" /></td>
                    <td className="px-5 py-3.5"><span className="mx-auto block h-8 w-24 animate-pulse rounded-lg bg-muted" /></td>
                  </tr>
                ))}
              {filtered.map((customer) => {
                const ltvVal = Number(customer.lifetime_value || 0);
                const isVipCust = ltvVal >= 1000;
                const isBlockedCust = Boolean(customer.is_blocked);

                return (
                  <tr key={customer.id} className="hover:bg-surface/50 transition-colors group [content-visibility:auto]">
                    {/* Customer Name & Avatar */}
                    <td className="px-5 py-3.5 text-start">
                      <button
                        type="button"
                        onClick={() => setSelected(customer)}
                        className="flex items-center gap-3 text-start w-full group/btn"
                      >
                        <span className="h-10 w-10 rounded-2xl bg-primary/10 text-primary grid place-items-center text-[13px] font-bold shrink-0 transition-transform group-hover/btn:scale-105">
                          {String(customer.name || "—").trim().split(/\s+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase()}
                        </span>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="text-[14px] font-semibold text-foreground group-hover/btn:text-primary transition-colors truncate">
                              {customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}
                            </span>
                            {isVipCust && (
                              <span title={isAr ? "عميل كبير" : "Top customer"} className="text-amber-500 shrink-0 text-[11px]">★</span>
                            )}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground flex items-center gap-2 mt-0.5">
                            <span>ID: {String(customer.id).slice(0, 8)}</span>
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
                    <td className="px-5 py-3.5 text-center">
                      <div className="flex items-center justify-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setSelected(customer)}
                          className="h-8 px-2.5 rounded-lg border border-border bg-card hover:bg-surface text-[11.5px] font-semibold text-foreground transition-colors"
                        >
                          {isAr ? "البروفايل والسجل" : "360 Profile"}
                        </button>
                        {customer.phone && (
                          <a
                            href={`https://wa.me/${customer.phone.replace(/[^0-9]/g, "")}`}
                            target="_blank"
                            rel="noreferrer"
                            title={isAr ? "محادثة واتساب" : "WhatsApp Chat"}
                            className="h-8 w-8 rounded-lg bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-600 grid place-items-center transition-colors"
                          >
                            <MessageCircle className="h-4 w-4" />
                          </a>
                        )}
                        <button
                          type="button"
                          onClick={() => navigate("/inbox")}
                          title={isAr ? "الانتقال إلى المحادثات" : "Go to Inbox"}
                          className="h-8 w-8 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary grid place-items-center transition-colors"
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
          <div className="py-16 text-center space-y-2">
            <Users className="h-8 w-8 mx-auto text-muted-foreground/50" />
            <div className="text-[14px] font-semibold text-foreground">
              {query ? (isAr ? `لا يوجد عملاء يطابقون "${query}"` : t("customers.empty", { q: query })) : (isAr ? "لا يوجد عملاء في هذه الفئة" : t("customers.none"))}
            </div>
            <p className="text-[12px] text-muted-foreground">
              {isAr ? "حاول تغيير كلمات البحث أو تصنيف الفلتر أعلاه." : "Try adjusting your search or filters."}
            </p>
          </div>
        )}

        {nextCursor && customers !== null && (
          <div className="border-t border-border p-3.5 text-center">
            <button
              type="button"
              onClick={loadMore}
              disabled={loadingMore}
              className="inline-flex items-center gap-2 rounded-xl border border-border px-4 py-2 text-[13px] font-medium hover:bg-surface disabled:opacity-60 transition-colors"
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
            className="relative w-full max-w-md rounded-2xl bg-card border border-border shadow-2xl p-6 space-y-4 text-foreground"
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

            <form onSubmit={handleAddCustomer} className="space-y-3">
              <label className="block space-y-1.5">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "الاسم" : "Name"} *
                </span>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder={isAr ? "اسم العميل" : "Customer name"}
                  required
                  maxLength={255}
                  autoFocus
                  className="w-full h-10 rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "رقم الهاتف" : "Phone"}
                </span>
                <input
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder={isAr ? "01xxxxxxxxx" : "01xxxxxxxxx"}
                  dir="ltr"
                  maxLength={31}
                  className="w-full h-10 rounded-xl border border-border bg-surface px-3 text-[13.5px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[12.5px] font-medium text-muted-foreground">
                  {isAr ? "البريد الإلكتروني" : "Email"}
                </span>
                <input
                  type="email"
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

              <div className="flex justify-end gap-2 pt-1">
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
                  className="inline-flex items-center gap-2 h-9 px-4 rounded-xl bg-primary text-primary-foreground text-[13px] font-semibold hover:opacity-90 disabled:opacity-50 transition-opacity"
                >
                  {savingCustomer && <Loader2 className="h-4 w-4 animate-spin" />}
                  {isAr ? "إضافة العميل" : "Add customer"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Customer 360 Drawer */}
      <CustomerDrawer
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
