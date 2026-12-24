import React, { useEffect, useRef, useState } from "react";
import {
  Search,
  Loader2,
  Users,
  MessageCircle,
  Inbox,
  X,
  AlertCircle,
} from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/dashboard/ui";
import { formatCurrency } from "@/lib/dashboardData";
import { api, apiCached, apiUrl, peekCache } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import CustomerDrawer from "@/components/customers/CustomerDrawer";
import { whatsappHref } from "@/lib/phoneLinks";
import { isTopCustomer } from "@/lib/customerIdentity";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { cn } from "@/lib/utils";
import { useNotificationSounds } from "@/hooks/useNotificationSounds";

/**
 * العملاء — index + profile in one page (approved model 2026-12-24,
 * customers-page/SPEC.md). The merchant's sentence: know who owes money
 * and whose turn it is to pay, open any customer's account from their
 * name, collect or send a statement — without leaving the page.
 *
 * Clean work header (no hero image — spec proposal, flagged to HAMED),
 * white surface, one prominent money card, filter chips wrap fully
 * visible (never clipped in a horizontal scroll), table fills the
 * remaining height
 * with internal scroll only. State comes from the data: the money strip
 * exists only when debt/deposit exists, first-day ≠ filtered-empty ≠
 * search-empty, and a failed receivables read is a visible error with
 * retry — never a silently missing strip.
 */

const IMPORT_REASONS = {
  missing_name: { ar: "الاسم مفقود", en: "Missing name" },
  invalid_contact: { ar: "رقم هاتف أو بريد غير صحيح", en: "Invalid phone or email" },
  duplicate: { ar: "مكرر — مسجل لعميل آخر", en: "Duplicate — already registered" },
};

function formatArabicDate(value, isAr) {
  if (!value) return "—";
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Africa/Cairo",
  });
}

const fmtCount = (value) => Number(value || 0).toLocaleString("en-US");

const btnSecondary =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-border bg-card px-3.5 text-[14px] font-semibold text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50";
const btnPrimary =
  "inline-flex h-9 items-center gap-2 rounded-lg bg-foreground px-3.5 text-[14px] font-bold text-card shadow-sm transition-colors hover:bg-primary hover:text-primary-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50";

export default function Customers() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [query, setQuery] = useState("");
  const [filterSegment, setFilterSegment] = useState("all");
  const [sortBy, setSortBy] = useState("due_asc");
  const seed = () => peekCache("/customers?limit=150&segment=all&sort=due_asc");
  const [customers, setCustomers] = useState(() => seed()?.items ?? null);
  const [summary, setSummary] = useState(() => seed()?.summary ?? null);
  const [selected, setSelected] = useState(null);
  const [nextCursor, setNextCursor] = useState(() => seed()?.next_cursor ?? null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reloadAttempt, setReloadAttempt] = useState(0);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [updatedAt, setUpdatedAt] = useState(null);
  const [receivables, setReceivables] = useState(null);
  const [receivablesError, setReceivablesError] = useState(null);
  const { playFor } = useNotificationSounds();
  const overdueSeenRef = useRef(null);
  const openerRef = useRef(null);

  // Write buttons follow the caller's grant (customers:write). Unknown
  // access (roles/me failed) shows them and the server's 403 decides —
  // the same rule the account panel uses; a known denial hides them
  // instead of offering a button that only fails.
  const [access, setAccess] = useState(null);
  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => live && setAccess(answer))
      .catch(() => live && setAccess({ unknown: true }));
    return () => { live = false; };
  }, []);
  const canWrite = !access || access.unknown || access.permissions?.has?.("customers:write");

  useEffect(() => {
    let alive = true;
    api("/customer-accounts/receivables/summary")
      .then((summaryAnswer) => {
        if (!alive) return;
        setReceivables(summaryAnswer);
        setReceivablesError(null);
        const overdue = summaryAnswer?.overdue_count ?? 0;
        // Sound axis: ring the shared chime (user's sound setting + quiet
        // hours honoured inside playFor) only when overdue grows.
        if (overdueSeenRef.current !== null && overdue > overdueSeenRef.current) {
          playFor({ kind: "customer_installment_overdue" });
        }
        overdueSeenRef.current = overdue;
      })
      .catch((err) => {
        if (!alive) return;
        // A failed money read must SAY so: the strip used to vanish
        // silently (catch→null) and the merchant read "no debt".
        setReceivablesError(
          err?.message ||
            (isAr
              ? "تعذر تحميل ملخص الدين والعربون — الأرصدة في الجدول قد لا تكون محدثة."
              : "Could not load the debt/deposit summary — table balances may be stale."),
        );
      });
    return () => { alive = false; };
  }, [reloadAttempt, isAr]);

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
  const [exportError, setExportError] = useState(null);
  const [exporting, setExporting] = useState(false);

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
    if (exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const params = new URLSearchParams();
      if (filterSegment !== "all") params.set("segment", filterSegment);
      if (debouncedQuery) params.set("search", debouncedQuery);
      // api() is JSON-only; the CSV is fetched with the session cookie and
      // handed to the browser as a file.
      const res = await fetch(apiUrl(`/customers/export.csv?${params.toString()}`), {
        credentials: "include",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = new Blob(["\ufeff", await res.blob()], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = "customers.csv"; a.click();
      URL.revokeObjectURL(url);
    } catch {
      // The throw used to die unhandled: the merchant clicked Export and
      // nothing at all happened on screen.
      setExportError(
        isAr
          ? "تعذر تصدير العملاء. تحقق من الاتصال وحاول مرة أخرى."
          : "Could not export customers. Check the connection and try again.",
      );
    } finally {
      setExporting(false);
    }
  }

  async function handleRestore(customer) {
    try {
      await api(`/customers/${customer.id}/unarchive`, { method: "POST" });
      setReloadAttempt((a) => a + 1);
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر استعادة العميل" : "Could not restore the customer"));
    }
  }

  useEffect(() => {
    if (!showAddForm) return undefined;
    const onKey = (event) => { if (event.key === "Escape" && !savingCustomer) setShowAddForm(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [showAddForm, savingCustomer]);

  useEffect(() => {
    if (!showImport) return undefined;
    const onKey = (event) => { if (event.key === "Escape" && !importBusy) setShowImport(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [showImport, importBusy]);

  // Global search deep-links a customer as /customers?customer=<id>: open
  // that customer's profile inside this page.
  const customerParam = searchParams.get("customer");
  useEffect(() => {
    if (customerParam) setSelected((prev) => (prev?.id === customerParam ? prev : { id: customerParam }));
  }, [customerParam]);

  function openProfile(customer, event) {
    openerRef.current = event?.currentTarget || document.activeElement;
    setSelected(customer);
  }

  function closeProfile() {
    setSelected(null);
    if (searchParams.has("customer")) {
      const next = new URLSearchParams(searchParams);
      next.delete("customer");
      setSearchParams(next, { replace: true });
    }
    // Focus returns to the name that opened the profile.
    requestAnimationFrame(() => openerRef.current?.focus?.());
  }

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
      const matchesView = !debouncedQuery
        && (filterSegment === "all"
          || (filterSegment === "vip" && isTopCustomer(created.lifetime_value)));
      if (matchesView) setCustomers((prev) => [created, ...(prev || [])]);
      setReloadAttempt((a) => a + 1);
      setShowAddForm(false);
      setNewName("");
      setNewPhone("");
      setNewEmail("");
      setSelected(created);
    } catch (err) {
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
  // email across the whole book). Debounced; a superseded answer is dropped.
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
    apiCached(`/customers?${params.toString()}`, { ttlMs: 0 })
      .then((response) => {
        if (!alive) return;
        setCustomers(response?.items || []);
        setNextCursor(response?.next_cursor || null);
        if (response?.summary) setSummary(response.summary);
        setUpdatedAt(new Date());
      })
      .catch((e) => alive && setError(e?.message || (isAr ? "تعذر تحميل قائمة العملاء." : "Could not load customers.")))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [reloadAttempt, isAr, debouncedQuery, filterSegment, sortBy]);

  function handleCustomerUpdated(updated) {
    if (updated.archived) {
      setCustomers((prev) => (prev || []).filter((c) => c.id !== updated.id));
      setReloadAttempt((a) => a + 1);
      return;
    }
    setCustomers((prev) =>
      (prev || []).map((c) => (c.id === updated.id ? { ...c, ...updated } : c))
    );
    if (selected?.id === updated.id) {
      setSelected((prev) => ({ ...prev, ...updated }));
    }
  }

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
    { id: "all", label: isAr ? "الكل" : "All", count: metrics?.total },
    { id: "debtors", label: isAr ? "عليه مبلغ" : "Owes money", count: summary?.debtors },
    { id: "overdue", label: isAr ? "متأخر" : "Overdue", count: summary?.overdue },
    { id: "due_7", label: isAr ? "قسط خلال 7 أيام" : "Due in 7 days", count: summary?.due_7_days },
    { id: "deposits", label: isAr ? "له عربون" : "Has deposit", count: summary?.deposits },
    { id: "vip", label: "VIP", count: metrics?.vips },
    { id: "loyal", label: isAr ? "منتظم" : "Regular", count: summary?.loyal },
    { id: "at_risk", label: isAr ? "معرض للانقطاع" : "At risk", count: summary?.at_risk },
    { id: "lapsed", label: isAr ? "منقطع" : "Lapsed", count: summary?.lapsed },
    { id: "blocked", label: isAr ? "محظور" : "Blocked", count: metrics?.blocked },
    { id: "archived", label: isAr ? "مؤرشف" : "Archived", count: summary?.archived },
  ];
  const activeSegment = segments.find((s) => s.id === filterSegment);

  // The approved model always carries the money strip; hiding it when
  // balances are zero left the table to stretch over the whole screen.
  const hasMoney = Boolean(receivables);
  const overdueAmount = Number(receivables?.overdue_amount || 0);

  const isFirstDay =
    customers !== null && metrics?.total === 0 && !debouncedQuery && filterSegment === "all" && !error;
  const isSearchEmpty = customers !== null && filtered.length === 0 && Boolean(debouncedQuery) && !error;
  const isFilteredEmpty =
    customers !== null && filtered.length === 0 && !debouncedQuery && filterSegment !== "all" && !error;
  const searchLooksLikePhone = /^[+0-9][0-9 \-]{5,}$/.test(debouncedQuery);

  function balanceCell(customer) {
    const balance = Number(customer.account_balance || 0);
    if (balance > 0) {
      return (
        <span className="font-semibold tabular-nums">
          {isAr ? "عليه " : "Owes "}
          {formatCurrency(balance)}
        </span>
      );
    }
    if (balance < 0) {
      return (
        <span className="font-semibold tabular-nums text-success">
          {isAr ? "له عربون " : "Deposit "}
          {formatCurrency(Math.abs(balance))}
        </span>
      );
    }
    return <span className="text-muted-foreground">{isAr ? "مسدد" : "Settled"}</span>;
  }

  function dueCell(customer) {
    if (!customer.nearest_due_date) return <span className="text-muted-foreground">—</span>;
    const overdueDays = customer.overdue_days;
    // Days until due, Cairo-dated like the server's overdue_days.
    const cairoToday = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date());
    const dueInDays = Math.round(
      (Date.parse(`${customer.nearest_due_date}T12:00:00Z`) - Date.parse(`${cairoToday}T12:00:00Z`)) / 86400000,
    );
    return (
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="tabular-nums">{formatArabicDate(customer.nearest_due_date, isAr)}</span>
        {customer.nearest_due_remaining != null && Number(customer.nearest_due_remaining) > 0 ? (
          <span className="text-[12px] leading-[18px] text-muted-foreground tabular-nums">
            {isAr ? "المتبقي " : "Remaining "}{formatCurrency(Number(customer.nearest_due_remaining))}
          </span>
        ) : null}
        {overdueDays != null && overdueDays > 0 ? (
          <Badge tone="destructive">
            {isAr ? `متأخر ${overdueDays} يوم` : `${overdueDays}d overdue`}
          </Badge>
        ) : dueInDays === 0 ? (
          <Badge tone="warning">{isAr ? "اليوم" : "Today"}</Badge>
        ) : dueInDays > 0 && dueInDays <= 7 ? (
          <Badge tone="warning">{isAr ? `خلال ${dueInDays} أيام` : `In ${dueInDays}d`}</Badge>
        ) : null}
      </span>
    );
  }

  function statusCell(customer) {
    if (customer.is_archived) return <Badge tone="muted">{isAr ? "مؤرشف" : "Archived"}</Badge>;
    if (customer.is_blocked) return <Badge tone="destructive">{isAr ? "محظور" : "Blocked"}</Badge>;
    // Same definitions as the at_risk/lapsed segments server-side, so the
    // badge and the chip that filters to it always agree.
    const lastPurchase = customer.last_purchase_at ? Date.parse(customer.last_purchase_at) : NaN;
    const daysSincePurchase = Number.isNaN(lastPurchase)
      ? null
      : (Date.now() - lastPurchase) / 86400000;
    if (daysSincePurchase != null && customer.orders_count >= 1 && daysSincePurchase >= 120) {
      return <Badge tone="muted">{isAr ? "منقطع" : "Lapsed"}</Badge>;
    }
    if (
      daysSincePurchase != null &&
      customer.orders_count >= 2 &&
      daysSincePurchase >= 45 &&
      daysSincePurchase < 120
    ) {
      return <Badge tone="warning">{isAr ? "معرض للانقطاع" : "At risk"}</Badge>;
    }
    return <Badge tone="success">{isAr ? "منتظم" : "Regular"}</Badge>;
  }

  function rowActions(customer) {
    const wa = !customer.is_blocked ? whatsappHref(customer.phone) : null;
    return (
      <div className="flex items-center justify-end gap-1">
        {filterSegment === "archived" && canWrite && (
          <button
            type="button"
            onClick={() => handleRestore(customer)}
            className="min-h-9 rounded-lg border border-border bg-card px-2.5 text-[12px] font-semibold hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
          >
            {isAr ? "استعادة" : "Restore"}
          </button>
        )}
        {wa ? (
          <a
            href={wa}
            target="_blank"
            rel="noreferrer"
            title={isAr ? "محادثة واتساب" : "WhatsApp chat"}
            aria-label={isAr ? `محادثة واتساب مع ${customer.name}` : `WhatsApp chat with ${customer.name}`}
            className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
          >
            <MessageCircle className="h-4 w-4" />
          </a>
        ) : (
          <span
            aria-hidden="true"
            title={customer.phone ? (isAr ? "محظور" : "Blocked") : (isAr ? "لا يوجد رقم هاتف" : "No phone number")}
            className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground/40"
          >
            <MessageCircle className="h-4 w-4" />
          </span>
        )}
        <button
          type="button"
          onClick={() => navigate(`/inbox?customer=${customer.id}`)}
          title={isAr ? "محادثات هذا العميل" : "This customer's conversations"}
          aria-label={isAr ? `محادثات ${customer.name}` : `${customer.name} conversations`}
          className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
        >
          <Inbox className="h-4 w-4" />
        </button>
      </div>
    );
  }

  const moneyCards = hasMoney
    ? [
        {
          key: "owed",
          label: isAr ? "إجمالي الدين على العملاء" : "Total owed by customers",
          value: Number(receivables.total_owed),
          badge: (
            <Badge tone="primary">
              <span className="tabular-nums">{fmtCount(receivables.debtors)}</span> {isAr ? "عميل" : "customers"}
            </Badge>
          ),
          basis: isAr ? "كل الحسابات المفتوحة، شامل المتأخر" : "All open accounts, including overdue",
          important: true,
        },
        {
                key: "overdue",
                label: isAr ? "متأخر عن الاستحقاق" : "Overdue",
                value: overdueAmount,
                badge: <Badge tone="destructive">{isAr ? "يحتاج متابعة" : "Needs follow-up"}</Badge>,
                basis:
                  summary?.overdue != null
                    ? isAr
                      ? `${fmtCount(summary.overdue)} عميل فات موعد قسطه`
                      : `${fmtCount(summary.overdue)} customers past their installment date`
                    : isAr
                      ? `${fmtCount(receivables.overdue_count)} قسط فات موعده`
                      : `${fmtCount(receivables.overdue_count)} installments past due`,
                important: false,
        },
        {
                key: "due7",
                label: isAr ? "مستحق خلال 7 أيام" : "Due in 7 days",
                value: Number(receivables.due_next_7_days),
                badge: <Badge tone="warning">{isAr ? "قريب" : "Soon"}</Badge>,
                basis:
                  summary?.due_7_days != null
                    ? isAr
                      ? `${fmtCount(summary.due_7_days)} عميل يستحق حتى ${formatArabicDate(new Date(Date.now() + 7 * 86400000).toISOString(), isAr)}`
                      : `${fmtCount(summary.due_7_days)} customers due by ${formatArabicDate(new Date(Date.now() + 7 * 86400000).toISOString(), isAr)}`
                    : isAr
                      ? "أقساط قادمة هذا الأسبوع"
                      : "Installments due this week",
                important: false,
        },
        {
                key: "deposits",
                label: isAr ? "عربون لهم عندنا" : "Deposits held for them",
                value: Number(receivables.deposits_held),
                badge: <Badge tone="success">{isAr ? "التزام علينا" : "We owe them"}</Badge>,
                basis:
                  summary?.deposits != null
                    ? isAr
                      ? `${fmtCount(summary.deposits)} عميل دفع مقدمًا`
                      : `${fmtCount(summary.deposits)} customers paid in advance`
                    : isAr
                      ? "دفعوه مقدمًا ويُخصم من فواتيرهم"
                      : "Paid in advance, deducted from invoices",
                important: false,
        },
      ]
    : [];

  return (
    <div
      dir={isAr ? "rtl" : "ltr"}
      // The shell wrapper already bounds this page to the main content
      // box (flex-1 + min-h-0). A hand-computed 100dvh-minus-offset
      // height drifted from the shell padding (32px assumed vs 56px
      // real at lg) and pushed the work cards' bottoms past the
      // overflow-hidden main, clipping them live. Never reintroduce
      // a viewport-height calc here.
      className="flex min-h-0 w-full flex-1 flex-col gap-3 bg-card px-5 py-4 motion-safe:animate-fade-in"
    >
      {/* Profile replaces the list inside the same page; the list stays
          mounted (hidden) so scroll/filters survive the round trip. */}
      <div className={cn("flex min-h-0 flex-1 flex-col gap-3", selected && "hidden")}>
        {/* Clean work header — no hero image on a list work page (spec
            proposal; flagged in the handoff for HAMED's word). */}
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
          <div className="min-w-[260px] flex-1">
            <h1 className="text-[20px] font-bold leading-7">{isAr ? "العملاء" : t("customers.title")}</h1>
            <p className="text-[12px] leading-[18px] text-muted-foreground">
              {isFirstDay
                ? isAr
                  ? "لا عملاء بعد — ابدأ بالاستيراد أو أضف أول عميل"
                  : "No customers yet — import or add the first customer"
                : metrics
                  ? isAr
                    ? `${fmtCount(metrics.total)} عميل · الأرصدة محدثة حتى ${formatArabicDate((updatedAt || new Date()).toISOString(), isAr)} · اليوم ${formatArabicDate(new Date().toISOString(), isAr)}`
                    : `${fmtCount(metrics.total)} customers · balances updated to ${formatArabicDate((updatedAt || new Date()).toISOString(), isAr)} · today ${formatArabicDate(new Date().toISOString(), isAr)}`
                  : isAr
                    ? "جارٍ تحميل العملاء…"
                    : "Loading customers…"}
            </p>
          </div>
          <div className="ms-auto flex shrink-0 flex-wrap items-center gap-2">
            {canWrite && (
              <button
                type="button"
                onClick={() => { setImportReport(null); setShowImport(true); }}
                className={btnSecondary}
              >
                {isAr ? "استيراد" : "Import"}
              </button>
            )}
            <button type="button" onClick={handleExport} disabled={exporting} className={cn(btnSecondary, "disabled:opacity-50")}>
              {exporting && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
              {isAr ? "تصدير" : "Export"}
            </button>
            {canWrite && (
              <button
                type="button"
                onClick={() => { setAddError(null); setShowAddForm(true); }}
                className={btnPrimary}
              >
                <span>{isAr ? "إضافة عميل" : "Add Customer"}</span>
              </button>
            )}
          </div>
        </div>

        {exportError && (
          <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-[14px] text-destructive">
            <span>{exportError}</span>
            <button type="button" onClick={handleExport} className="shrink-0 font-semibold underline hover:opacity-80">
              {isAr ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        )}

        {receivablesError && (
          <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-[14px] text-destructive">
            <span className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              {receivablesError}
            </span>
            <button
              type="button"
              onClick={() => setReloadAttempt((a) => a + 1)}
              className="shrink-0 font-semibold underline hover:opacity-80"
            >
              {isAr ? "إعادة المحاولة" : "Retry"}
            </button>
          </div>
        )}

        {/* Dynamic money strip: only when money actually exists. One
            prominent card (overdue when present), the rest neutral. */}
        {hasMoney && (
          <section aria-label={isAr ? "ملخص أموال العملاء" : "Customer money summary"}>
            <div
              className="grid gap-3"
              style={{ gridTemplateColumns: moneyCards.length === 4 ? "1.25fr 1fr 1fr 0.85fr" : `repeat(${moneyCards.length}, minmax(0, 1fr))` }}
            >
              {moneyCards.map((card) => (
                <div
                  key={card.key}
                  className={cn(
                    "min-w-0 rounded-xl border bg-card px-4 py-3",
                    card.important ? "border-primary/60 bg-primary/5" : "border-border",
                  )}
                >
                  <div className="flex items-center gap-2">
                    <span className="text-[14px] font-semibold leading-5 text-muted-foreground">{card.label}</span>
                    {card.badge}
                  </div>
                  <div className="text-[24px] font-bold leading-8 tabular-nums">
                    {formatCurrency(card.value)}
                  </div>
                  <p className="text-[12px] leading-[18px] text-muted-foreground">{card.basis}</p>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Filters: chips WRAP onto as many rows as they need — every
            chip fully visible, never clipped inside a horizontal
            scroll strip (HAMED 2026-12-24). Search and sort wrap
            with them. First day has nothing to filter. */}
        {!isFirstDay && (
        <div className="flex w-full min-w-0 max-w-full flex-wrap items-center gap-2">
          <div
            className="flex min-w-0 flex-wrap items-center gap-1.5"
            role="group"
            aria-label={isAr ? "تصفية العملاء" : "Filter customers"}
          >
            {segments.map((seg) => (
              <button
                key={seg.id}
                type="button"
                aria-pressed={filterSegment === seg.id}
                onClick={() => setFilterSegment(seg.id)}
                className={cn(
                  "inline-flex h-8 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-[13px] leading-5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50",
                  filterSegment === seg.id
                    ? "border-foreground bg-foreground font-semibold text-card"
                    : "border-border bg-card text-muted-foreground hover:bg-surface hover:text-foreground",
                )}
              >
                {seg.label}
                {seg.count != null ? (
                  <span
                    className={cn(
                      "rounded-full px-1.5 text-[12px] font-semibold leading-4 tabular-nums",
                      filterSegment === seg.id
                        ? "bg-primary text-primary-foreground"
                        : "bg-muted text-muted-foreground",
                    )}
                  >
                    {fmtCount(seg.count)}
                  </span>
                ) : null}
              </button>
            ))}
          </div>
          <div className="relative min-w-[220px] flex-1 basis-[260px]">
            <Search className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label={t("customers.search")}
              placeholder={isAr ? "ابحث بالاسم أو رقم الهاتف" : t("customers.search")}
              className="h-9 w-full rounded-lg border border-border bg-card pe-8 ps-9 text-[14px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label={isAr ? "مسح البحث" : "Clear search"}
                className="absolute end-1 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          <select
            aria-label={isAr ? "ترتيب العملاء" : "Sort customers"}
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="h-9 shrink-0 rounded-lg border border-border bg-card px-2 text-[14px] font-medium text-foreground outline-none focus:ring-2 focus:ring-primary/40"
          >
            <option value="due_asc">{isAr ? "الأقرب استحقاقًا" : "Nearest due first"}</option>
            <option value="balance_desc">{isAr ? "الأعلى رصيدًا عليه" : "Highest balance owed"}</option>
            <option value="ltv_desc">{isAr ? "الأعلى مشتريات" : "Highest purchases"}</option>
            <option value="newest">{isAr ? "الأحدث تسجيلاً" : "Newest"}</option>
            <option value="name_asc">{isAr ? "الاسم أ–ي" : "Name (A–Z)"}</option>
          </select>
        </div>
        )}

        {loading && customers !== null && (
          <p role="status" className="flex items-center gap-2 text-[12px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" />
            {isAr ? "جارٍ تحديث القائمة…" : "Updating the list…"}
          </p>
        )}

        {error && (
          <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-[14px] text-destructive">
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

        {/* Table fills the remaining height; internal scroll only. In RTL
            the first column (العميل) is rightmost and إجراءات leftmost. */}
        <div
          aria-busy={loading || undefined}
          className={cn(
            "relative flex min-h-[240px] flex-1 flex-col overflow-hidden rounded-xl border border-border bg-card transition-opacity",
            loading && customers !== null && "opacity-60",
          )}
        >
          {isFirstDay ? (
            <div className="flex min-h-0 flex-1 flex-col justify-between gap-6 overflow-y-auto p-6 text-center sm:p-8">
              <div className="mx-auto w-full max-w-3xl">
                <Users className="mx-auto h-8 w-8 text-muted-foreground/50" />
                <h2 className="mt-3 text-[16px] font-semibold leading-6">
                  {isAr ? "أول يوم: لا عملاء بعد" : "First day: no customers yet"}
                </h2>
                <p className="mx-auto mt-1 max-w-md text-[14px] text-muted-foreground">
                  {isAr
                    ? "استورد عملاءك الحاليين من ملف، أو أضف أول عميل — وهيظهر هنا تلقائيًا أول ما يشتري من الكاشير أو يبعت رسالة."
                    : "Import your existing customers from a file, or add the first one — they also appear here after a till purchase or a message."}
                </p>
                <div className="mx-auto mt-6 grid w-full max-w-3xl gap-3 text-start sm:grid-cols-3">
                  {[
                    isAr
                      ? ["استورد من ملف", "Excel أو CSV: الاسم والهاتف والوسوم."]
                      : ["Import from a file", "Excel or CSV: name, phone and tags."],
                    isAr
                      ? ["راجع قبل الاعتماد", "نعاين المكرر والخاطئ قبل كتابة أي شيء."]
                      : ["Review before saving", "Duplicates and bad rows are previewed first."],
                    isAr
                      ? ["ابدأ التحصيل", "الأقساط القادمة والمتأخرة تظهر هنا، والتذكير بموافقتك فقط."]
                      : ["Start collecting", "Due and overdue installments land here; reminders need your click."],
                  ].map(([title, body], i) => (
                    <div key={title} className="flex min-h-[132px] flex-col rounded-xl border border-border bg-card p-4">
                      <div className="grid h-7 w-7 place-items-center rounded-full bg-primary/10 text-[12px] font-bold text-primary tabular-nums">
                        {i + 1}
                      </div>
                      <h3 className="mt-2 text-[14px] font-semibold leading-5">{title}</h3>
                      <p className="mt-0.5 text-[12px] leading-[18px] text-muted-foreground">{body}</p>
                    </div>
                  ))}
                </div>
                {canWrite && (
                  <div className="mt-4 flex justify-center gap-2">
                    <button type="button" onClick={() => { setImportReport(null); setShowImport(true); }} className={btnPrimary}>
                      {isAr ? "استيراد العملاء" : "Import customers"}
                    </button>
                    <button type="button" onClick={() => { setAddError(null); setShowAddForm(true); }} className={btnSecondary}>
                      {isAr ? "إضافة عميل يدويًا" : "Add manually"}
                    </button>
                  </div>
                )}
              </div>
            </div>
          ) : isSearchEmpty || isFilteredEmpty ? (
            <div className="flex min-h-0 flex-1 flex-col justify-between gap-6 overflow-y-auto p-6 text-center sm:p-8">
              <div className="mx-auto w-full max-w-3xl">
                <Users className="mx-auto h-8 w-8 text-muted-foreground/50" />
                <h2 className="mt-3 text-[16px] font-semibold leading-6">
                  {isSearchEmpty
                    ? isAr
                      ? `لا يوجد عميل يطابق «${debouncedQuery}»`
                      : `No customer matches "${debouncedQuery}"`
                    : isAr
                      ? `لا يوجد عملاء في «${activeSegment?.label}»`
                      : `No customers in "${activeSegment?.label}"`}
                </h2>
                <p className="mx-auto mt-1 max-w-md text-[14px] text-muted-foreground">
                  {isSearchEmpty
                    ? isAr
                      ? "جرّب جزءًا من الاسم أو آخر 4 أرقام من الهاتف."
                      : "Try part of the name or the last 4 phone digits."
                    : isAr
                      ? "غيّر التصفية لعرض باقي العملاء."
                      : "Change the filter to see the rest of the book."}
                </p>
                <div className="mt-4 flex justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => { setQuery(""); setFilterSegment("all"); }}
                    className={btnSecondary}
                  >
                    {isAr ? "مسح البحث والتصفية" : "Clear search and filter"}
                  </button>
                  {canWrite && (
                    <button
                      type="button"
                      onClick={() => {
                        setAddError(null);
                        if (searchLooksLikePhone) setNewPhone(debouncedQuery);
                        setShowAddForm(true);
                      }}
                      className={btnPrimary}
                    >
                      {searchLooksLikePhone && isAr
                        ? `إضافة عميل برقم ${debouncedQuery}`
                        : isAr
                          ? "إضافة عميل جديد"
                          : "Add a new customer"}
                    </button>
                  )}
                </div>
                {/* The rest of the book, one tap away — real segment
                    counts, so the empty panel carries the workflow
                    instead of a void. */}
                <div className="mx-auto mt-8 grid w-full max-w-3xl grid-cols-2 gap-3 text-start sm:grid-cols-4">
                  {segments.filter((seg) => seg.id !== filterSegment).slice(0, 8).map((seg) => (
                    <button
                      key={seg.id}
                      type="button"
                      onClick={() => { setQuery(""); setFilterSegment(seg.id); }}
                      className="rounded-xl border border-border bg-card px-4 py-3 text-start transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                    >
                      <span className="block text-[20px] font-bold leading-7 tabular-nums">{seg.count != null ? fmtCount(seg.count) : "—"}</span>
                      <span className="block text-[12px] leading-[18px] text-muted-foreground">{seg.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <>
              {/* Mobile cards */}
              <div
                className="scrollbar-thin min-h-0 flex-1 divide-y divide-border overflow-y-auto sm:hidden"
                onScroll={(e) => {
                  const el = e.currentTarget;
                  if (el.scrollHeight - el.scrollTop - el.clientHeight < 240) loadMore();
                }}
              >
                {filtered.map((customer) => (
                  <div key={customer.id} className="space-y-2 p-4">
                    <button
                      type="button"
                      onClick={(e) => openProfile(customer, e)}
                      aria-label={isAr ? `فتح سجل ${customer.name || "العميل"}` : `Open ${customer.name || "customer"}'s profile`}
                      className="flex w-full items-center gap-3 rounded-lg text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                    >
                      <span className="min-w-0 flex-1">
                        <span className="block text-[14px] font-semibold" title={customer.name}>
                          {customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}
                        </span>
                        <span className="block text-[12px] text-muted-foreground">
                          {customer.phone ? <bdi className="tabular-nums">{customer.phone}</bdi> : isAr ? "بدون رقم هاتف" : "No phone"}
                        </span>
                      </span>
                      <span className="shrink-0 text-end">{statusCell(customer)}</span>
                    </button>
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
                      <span>{balanceCell(customer)}</span>
                      <span>{dueCell(customer)}</span>
                      <span className="ms-auto">{rowActions(customer)}</span>
                    </div>
                  </div>
                ))}
              </div>

              <div
                className={cn(
                  "scrollbar-thin hidden min-h-0 overflow-auto sm:block",
                  // Few rows: the table keeps its compact height and
                  // the work panel below takes the remaining space —
                  // rows are never stretched to fill the screen. The
                  // table may still SHRINK (and scroll internally) so
                  // the work panel keeps its natural height instead of
                  // its cards overlapping their bottom border.
                  filtered.length > 0 && filtered.length <= 8 ? "flex-[0_1_auto]" : "flex-1",
                )}
                onScroll={(e) => {
                  const el = e.currentTarget;
                  if (el.scrollHeight - el.scrollTop - el.clientHeight < 240) loadMore();
                }}
              >
                <table className="w-full min-w-[1180px] table-fixed text-start [&_td]:whitespace-normal [&_th]:whitespace-normal" aria-label={isAr ? "العملاء" : "Customers"}>
                  <colgroup>
                    <col style={{ width: "18%" }} />
                    <col style={{ width: "9%" }} />
                    <col style={{ width: "11%" }} />
                    <col style={{ width: "8%" }} />
                    <col style={{ width: "10%" }} />
                    <col style={{ width: "11%" }} />
                    <col style={{ width: "12%" }} />
                    <col style={{ width: "8%" }} />
                    <col style={{ width: "8%" }} />
                    <col style={{ width: "5%" }} />
                  </colgroup>
                  <thead className="sticky top-0 z-10 bg-card">
                    <tr className="border-b border-border text-[12px] font-semibold leading-[18px] text-muted-foreground">
                      <th className="px-3 py-2 text-start">{t("customers.col.customer")}</th>
                      <th className="px-3 py-2 text-start">{t("customers.col.lastPurchase")}</th>
                      <th className="px-3 py-2 text-end">{t("customers.col.purchases")}</th>
                      <th className="px-3 py-2 text-end">{t("customers.col.ordersCount")}</th>
                      <th className="px-3 py-2 text-end">{t("customers.col.avgPurchase")}</th>
                      <th className="px-3 py-2 text-end">{t("customers.col.balance")}</th>
                      <th className="px-3 py-2 text-start">{t("customers.col.nearestDue")}</th>
                      <th className="px-3 py-2 text-start">{t("customers.col.customerSince")}</th>
                      <th className="px-3 py-2 text-start">{t("customers.col.status")}</th>
                      <th className="px-3 py-2 text-end">{t("customers.col.actions")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {customers === null && loading && !error &&
                      Array.from({ length: 10 }, (_, i) => (
                        <tr key={`skeleton-${i}`} aria-hidden="true" className="h-11">
                          <td className="px-3 py-2">
                            <span className="block h-4 w-32 rounded bg-muted motion-safe:animate-pulse" />
                          </td>
                          {Array.from({ length: 9 }, (_, j) => (
                            <td key={j} className="px-3 py-2">
                              <span className="block h-4 w-16 rounded bg-muted motion-safe:animate-pulse" />
                            </td>
                          ))}
                        </tr>
                      ))}
                    {filtered.map((customer) => (
                      <tr
                        key={customer.id}
                        onClick={(e) => {
                          if (e.target.closest("a,button")) return;
                          openProfile(customer, e);
                        }}
                        className="cursor-pointer transition-colors hover:bg-surface/60 [content-visibility:auto] [&_td]:py-1.5"
                      >
                        <td className="px-3 py-2">
                          <span className="block min-w-0">
                            <button
                              onClick={(e) => openProfile(customer, e)}
                              aria-label={isAr ? `فتح سجل ${customer.name || "العميل"}` : `Open ${customer.name || "customer"}'s profile`}
                              title={customer.name}
                              className="block w-full max-w-full rounded text-start text-[14px] font-semibold leading-5 text-foreground [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2] overflow-hidden hover:text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                            >
                              {customer.name || (isAr ? "عميل بدون اسم" : "Unnamed")}
                            </button>
                            <span className="block text-[12px] leading-[18px] text-muted-foreground">
                              {customer.phone ? (
                                <bdi className="tabular-nums">{customer.phone}</bdi>
                              ) : (
                                isAr ? "بدون رقم هاتف" : "No phone number"
                              )}
                            </span>
                          </span>
                        </td>
                        <td className="px-3 py-2 text-[14px] tabular-nums [overflow-wrap:anywhere]">
                          {customer.last_purchase_at
                            ? formatArabicDate(customer.last_purchase_at, isAr)
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-end font-semibold tabular-nums">
                          {formatCurrency(Number(customer.lifetime_value || 0))}
                        </td>
                        <td className="px-3 py-2 text-end tabular-nums">{customer.orders_count ?? 0}</td>
                        <td className="px-3 py-2 text-end tabular-nums">
                          {Number(customer.orders_count) > 0
                            ? formatCurrency(Number(customer.lifetime_value || 0) / Number(customer.orders_count))
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-end text-[14px]">{balanceCell(customer)}</td>
                        <td className="px-3 py-2 text-[14px]">{dueCell(customer)}</td>
                        <td className="px-3 py-2 text-[14px] tabular-nums">
                          {customer.created_at ? formatArabicDate(customer.created_at, isAr) : "—"}
                          {(customer.tags || []).length > 0 ? (
                            <span className="block truncate text-[12px] leading-[18px] text-muted-foreground" title={(customer.tags || []).join(isAr ? "، " : ", ")}>
                              {(customer.tags || []).join(isAr ? "، " : ", ")}
                            </span>
                          ) : null}
                        </td>
                        <td className="px-3 py-2">{statusCell(customer)}</td>
                        <td className="px-3 py-2">{rowActions(customer)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {filtered.length > 0 && filtered.length <= 8 && summary && (
                <section
                  aria-label={isAr ? "شغل العملاء" : "Customer work"}
                  className="hidden min-h-min flex-1 flex-col gap-3 border-t border-border bg-card p-3 sm:flex"
                >
                  <div className="grid min-h-0 flex-1 grid-cols-2 gap-3 xl:grid-cols-4">
                    {[
                      { id: "overdue", label: isAr ? "متأخر عن الاستحقاق" : "Overdue", count: summary.overdue, hint: isAr ? "افتحهم ورتّب التذكير بموافقتك" : "Open them and queue reminders with your approval" },
                      { id: "due_7", label: isAr ? "قسط خلال 7 أيام" : "Due in 7 days", count: summary.due_7_days, hint: isAr ? "الأقساط القادمة هذا الأسبوع" : "Installments landing this week" },
                      { id: "debtors", label: isAr ? "عليهم مبلغ" : "Owe money", count: summary.debtors, hint: isAr ? "كل الحسابات المفتوحة" : "Every open account" },
                      { id: "deposits", label: isAr ? "لهم عربون عندنا" : "Deposits held", count: summary.deposits, hint: isAr ? "دفعوه مقدمًا ويُخصم من فواتيرهم" : "Paid in advance, deducted from invoices" },
                    ].map((card) => (
                      <button
                        key={card.id}
                        type="button"
                        onClick={() => setFilterSegment(card.id)}
                        className="flex min-h-[92px] flex-col justify-between overflow-hidden rounded-xl border border-border bg-card px-4 py-2.5 text-start transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                      >
                        <span className="block w-full text-start">
                          {/* Count and label share one line: stacked, the
                              card's natural height exceeded its grid row
                              at short viewports and the hint line crossed
                              the card's bottom border live. */}
                          <span className="flex items-baseline gap-2">
                            <span className="text-[24px] font-bold leading-8 tabular-nums">{fmtCount(card.count ?? 0)}</span>
                            <span className="truncate text-[14px] font-semibold leading-5">{card.label}</span>
                          </span>
                          <span className="mt-0.5 block truncate text-[12px] leading-[18px] text-muted-foreground">
                            {filtered.filter((row) => (row.segments || []).includes(card.id)).slice(0, 3).map((row) => row.name).join("، ") || (isAr ? "مفيش أسماء في الشريحة دي دلوقتي" : "No names in this segment right now")}
                          </span>
                        </span>
                        <span className="mt-2 block w-full text-start text-[12px] leading-[18px] text-muted-foreground">{card.hint}</span>
                      </button>
                    ))}
                  </div>
                  <div className="grid min-h-0 flex-1 grid-cols-2 gap-3 xl:grid-cols-4">
                    {[
                      { value: fmtCount(summary.total ?? 0), label: isAr ? "كل العملاء" : "All customers", hint: isAr ? `معروض ${fmtCount(filtered.length)} منهم في الجدول` : `${fmtCount(filtered.length)} of them in the table` },
                      { value: fmtCount(summary.active ?? 0), label: isAr ? "عميل نشط" : "Active customers", hint: isAr ? "اشتروا أو تواصلوا مؤخرًا" : "Bought or contacted recently" },
                      { value: formatCurrency(Number(summary.total_lifetime_value || 0)), label: isAr ? "إجمالي المشتريات" : "Lifetime purchases", hint: isAr ? "قيمة كل ما اشتروه من المحل" : "Everything they ever bought" },
                      { value: formatCurrency(Number(summary.average_lifetime_value || 0)), label: isAr ? "متوسط قيمة العميل" : "Average customer value", hint: isAr ? `VIP: ${fmtCount(summary.vip ?? 0)} عميل` : `VIP: ${fmtCount(summary.vip ?? 0)} customers` },
                    ].map((card) => (
                      <div key={card.label} className="flex min-h-[92px] flex-col justify-between overflow-hidden rounded-xl border border-border bg-card px-4 py-2.5">
                        <span className="block w-full text-start">
                          <span className="flex items-baseline gap-2">
                            <span className="text-[24px] font-bold leading-8 tabular-nums">{card.value}</span>
                            <span className="truncate text-[14px] font-semibold leading-5">{card.label}</span>
                          </span>
                        </span>
                        <span className="mt-2 block w-full text-start text-[12px] leading-[18px] text-muted-foreground">{card.hint}</span>
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {customers === null && loading && !error && (
                <span role="status" className="sr-only">
                  {isAr ? "جارٍ تحميل العملاء…" : "Loading customers…"}
                </span>
              )}

              {loadingMore && (
                <div
                  role="status"
                  className="pointer-events-none absolute bottom-3 start-1/2 flex -translate-x-1/2 items-center gap-2 rounded-full border border-border bg-card px-3 py-1.5 text-[12px] font-medium text-muted-foreground shadow-sm rtl:translate-x-1/2"
                >
                  <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" />
                  {isAr ? "جارٍ تحميل المزيد…" : "Loading more…"}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Customer profile inside the page (account first when in debt). */}
      {selected && (
        <CustomerDrawer
          key={selected.id}
          variant="page"
          customer={selected}
          canWrite={canWrite}
          onClose={closeProfile}
          onCustomerUpdated={handleCustomerUpdated}
        />
      )}

      {/* Add Customer dialog */}
      {showAddForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => !savingCustomer && setShowAddForm(false)}>
          <div className="absolute inset-0 bg-black/50" />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-customer-title"
            className="relative w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-5 text-foreground shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h3 id="add-customer-title" className="text-[16px] font-semibold leading-6">
                {isAr ? "إضافة عميل جديد" : "Add a new customer"}
              </h3>
              <button
                type="button"
                aria-label={isAr ? "إغلاق" : "Close"}
                disabled={savingCustomer}
                onClick={() => setShowAddForm(false)}
                className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleAddCustomer} className="space-y-3">
              <label className="block">
                <span className="text-[12px] font-medium text-muted-foreground">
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
                  className="mt-1 h-9 w-full rounded-lg border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block">
                <span className="text-[12px] font-medium text-muted-foreground">
                  {isAr ? "رقم الهاتف" : "Phone"}
                </span>
                <input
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
                  className="mt-1 h-9 w-full rounded-lg border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <label className="block">
                <span className="text-[12px] font-medium text-muted-foreground">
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
                  className="mt-1 h-9 w-full rounded-lg border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>

              {addError && (
                <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-[14px] text-destructive">
                  {addError}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  disabled={savingCustomer}
                  onClick={() => setShowAddForm(false)}
                  className={cn(btnSecondary, "disabled:opacity-60")}
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button
                  type="submit"
                  disabled={savingCustomer || !newName.trim()}
                  className={cn(btnPrimary, "disabled:opacity-50")}
                >
                  {savingCustomer && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
                  {isAr ? "إضافة العميل" : "Add customer"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {showImport && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={() => !importBusy && setShowImport(false)}>
          <div className="absolute inset-0 bg-black/50" />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="import-customers-title"
            className="relative w-full max-w-md space-y-3 rounded-xl border border-border bg-card p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="import-customers-title" className="text-[16px] font-semibold leading-6">
              {isAr ? "استيراد عملاء من CSV" : "Import customers from CSV"}
            </h3>
            <p className="text-[12px] leading-[18px] text-muted-foreground">
              {isAr
                ? "الأعمدة: name, phone, email, tags (أو الاسم، الهاتف، البريد، وسوم). سنعاين أولاً ونخبرك بالمكرر والخاطئ قبل كتابة أي شيء."
                : "Columns: name, phone, email, tags. We preview first and report duplicates and bad rows before writing anything."}
            </p>
            <input
              type="file"
              accept=".csv,text/csv"
              aria-label={isAr ? "ملف CSV" : "CSV file"}
              onChange={(e) => handleImportFile(e.target.files?.[0])}
              className="w-full text-[14px]"
            />
            {importBusy && (
              <p role="status" className="text-[12px] text-muted-foreground">
                {isAr ? "جارٍ المعالجة…" : "Working…"}
              </p>
            )}
            {importReport?.error && (
              <p role="alert" className="text-[12px] text-destructive">{importReport.error}</p>
            )}
            {importReport && !importReport.error && (
              <div role="status" className="rounded-lg bg-surface px-3 py-2 text-[12px]">
                {isAr
                  ? `إجمالي ${importReport.total} · هيتضاف ${importReport.created} · مكرر ${importReport.duplicates} · أخطاء ${importReport.errors.length}`
                  : `Total ${importReport.total} · to add ${importReport.created} · duplicates ${importReport.duplicates} · errors ${importReport.errors.length}`}
                {importReport.errors.slice(0, 5).map((e) => (
                  <div key={e.line} className="text-destructive">
                    {isAr ? `سطر ${e.line}: ` : `Line ${e.line}: `}
                    {IMPORT_REASONS[e.reason]
                      ? isAr
                        ? IMPORT_REASONS[e.reason].ar
                        : IMPORT_REASONS[e.reason].en
                      : e.reason}
                  </div>
                ))}
                {importReport.errors.length > 5 && (
                  <div className="text-muted-foreground">
                    {isAr
                      ? `و${importReport.errors.length - 5} أخطاء أخرى`
                      : `and ${importReport.errors.length - 5} more errors`}
                  </div>
                )}
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={importBusy}
                onClick={() => setShowImport(false)}
                className={cn(btnSecondary, "disabled:opacity-50")}
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
              {importContent && importReport && !importReport.error && (
                <button
                  type="button"
                  disabled={importBusy || importReport.created === 0}
                  onClick={confirmImport}
                  className={cn(btnPrimary, "disabled:opacity-50")}
                >
                  {isAr ? `استيراد ${importReport.created}` : `Import ${importReport.created}`}
                </button>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
