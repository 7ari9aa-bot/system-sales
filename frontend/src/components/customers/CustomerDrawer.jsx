import React, { useEffect, useRef, useState } from "react";
import {
  X,
  Phone,
  Mail,
  MessageCircle,
  ShoppingBag,
  Clock,
  CheckCircle2,
  UserRound,
  ShieldAlert,
  ShieldCheck,
  Tag,
  Plus,
  Send,
  Receipt,
  FileText,
  BadgeCheck,
  Info,
  Calendar,
  AlertCircle,
  Loader2,
} from "lucide-react";
import ChannelIcon from "@/components/dashboard/ChannelIcon";
import { Badge } from "@/components/dashboard/ui";
import { formatCurrency } from "@/lib/regional";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { telHref, whatsappHref } from "@/lib/phoneLinks";
import { customerInitials, isTopCustomer } from "@/lib/customerIdentity";
import useDrawerFocus from "@/lib/useDrawerFocus";
import CustomerAccountPanel from "./CustomerAccountPanel";
import CustomerProfileExtras from "./CustomerProfileExtras";

const EVENT_ICONS = {
  order: ShoppingBag,
  conversation: MessageCircle,
  message: MessageCircle,
  task: CheckCircle2,
  note: UserRound,
  system: Info,
};

// Order statuses arrive from the API as English machine words ("confirmed"); the
// record page must show the merchant's language, never the raw word. Unknown
// future statuses fall back to the raw word rather than a blank badge.
const ORDER_STATUS_LABELS = {
  created: { ar: "جديد", en: "Created" },
  pending: { ar: "قيد الانتظار", en: "Pending" },
  confirmed: { ar: "مؤكّد", en: "Confirmed" },
  processing: { ar: "قيد التجهيز", en: "Processing" },
  paid: { ar: "مدفوع", en: "Paid" },
  stock_reserved: { ar: "محجوز المخزون", en: "Stock reserved" },
  fulfilled: { ar: "مُنفَّذ", en: "Fulfilled" },
  completed: { ar: "مكتمل", en: "Completed" },
  shipped: { ar: "تم الشحن", en: "Shipped" },
  delivered: { ar: "تم التوصيل", en: "Delivered" },
  cancelled: { ar: "ملغى", en: "Cancelled" },
  returned: { ar: "مُرجَع", en: "Returned" },
  draft: { ar: "مسودة", en: "Draft" },
};

const CHANNEL_LABELS = {
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  instagram: { ar: "إنستجرام", en: "Instagram" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  telegram: { ar: "تيليجرام", en: "Telegram" },
  webchat: { ar: "ويب شات", en: "Web Chat" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
};

function channelLabel(channel, isAr) {
  const entry = CHANNEL_LABELS[channel];
  return entry ? (isAr ? entry.ar : entry.en) : channel;
}

function orderStatusLabel(status, lang) {
  const entry = ORDER_STATUS_LABELS[status];
  if (!entry) return status;
  return lang === "ar" ? entry.ar : entry.en;
}

function formatDate(value, lang = "ar") {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function CustomerDrawer({ customer, onClose, onCustomerUpdated }) {
  const _t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [record, setRecord] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  // The profile opens on the account (دين/عربون): it IS the customer
  // account now, not a separate screen (HAMED, 2026-12-23).
  const [activeTab, setActiveTab] = useState("account"); // account | overview | orders | timeline | insights
  const [retryAttempt, setRetryAttempt] = useState(0);

  // Tags & Notes states
  const [newTag, setNewTag] = useState("");
  const [addingTag, setAddingTag] = useState(false);
  const [newNote, setNewNote] = useState("");
  const [addingNote, setAddingNote] = useState(false);
  const [togglingBlock, setTogglingBlock] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState({ name: "", phone: "", email: "" });
  const [savingEdit, setSavingEdit] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [ordersLimit, setOrdersLimit] = useState(50);
  const [actionError, setActionError] = useState("");
  const closeRef = useRef(null);

  // aria-modal means keyboard behaviour too: Escape closes, focus starts
  // on the close button, Tab cycles inside the drawer, and focus returns
  // to whatever opened it (shared hook; this drawer had return+Escape
  // but no trap, so Tab walked out behind the backdrop).
  const drawerRef = useDrawerFocus({
    open: Boolean(customer?.id),
    onClose,
    initialFocusRef: closeRef,
  });

  useEffect(() => {
    if (!customer?.id) {
      setRecord(null);
      return undefined;
    }
    let alive = true;
    // B-07: NOTHING carries across customers — tab, draft tag/note, edit
    // form and errors all reset when the drawer opens another person.
    setRecord(null);
    setError(null);
    setActionError("");
    setActiveTab("account");
    setNewTag("");
    setNewNote("");
    setEditing(false);
    setOrdersLimit(50);
    setLoading(true);
    api(`/customers/${customer.id}/360?limit=${ordersLimit}&timeline_limit=100`)
      .then((data) => {
        if (alive) setRecord(data);
      })
      .catch((e) => {
        if (alive) setError(e?.message || (isAr ? "تعذر تحميل بيانات العميل الكاملة." : "Could not load the customer record."));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [customer?.id, retryAttempt, isAr, ordersLimit]);

  if (!customer) return null;

  const profile = record?.customer || customer;
  const isBlocked = Boolean(profile.is_blocked);
  const orders = record?.orders || [];
  const timeline = record?.timeline || [];
  const identities = record?.identities || [];
  const tags = record?.tags || [];
  const notes = record?.notes || [];

  const ltv = Number(profile.lifetime_value || 0);
  // Money split (B12): the lifetime value is the NET after returns, and a fully
  // returned sale used to read as "spent EGP 0" with no purchase and no return
  // anywhere. The summary names all three — gross purchases, returns, net —
  // from the 360 payments block (orders_total is committed gross, refunded_total
  // is what came back, net_collected is what stayed).
  const payments = record?.payments || null;
  const gross = Number(payments?.orders_total || 0);
  const refunded = Number(payments?.refunded_total || 0);
  const returns = record?.returns || [];
  // Total orders is the server's count, not the length of the page it returned: the
  // drawer asks for at most 50 orders, so a customer with more showed "Total Orders: 50"
  // (and an average order value divided by 50). Older responses without the count fall
  // back to the page length.
  const ordersCount = record?.stats?.orders_total ?? orders.length;
  // Average order value is over the GROSS committed purchases, not the net:
  // a 450 sale fully returned is still a 450 order — dividing the net (0)
  // by the count showed "average order EGP 0" and hid the sale again.
  const aov = ordersCount > 0 ? gross / ordersCount : 0;
  const isVip = isTopCustomer(ltv);

  // Toggle Block status
  async function handleToggleBlock() {
    setActionError("");
    if (togglingBlock || !customer?.id) return;
    const question = isBlocked
      ? (isAr ? "فك حظر هذا العميل؟" : "Unblock this customer?")
      : (isAr ? "حظر هذا العميل؟ لن تصله ردود المتجر." : "Block this customer? They will stop receiving store replies.");
    if (!window.confirm(question)) return;
    setTogglingBlock(true);
    const action = isBlocked ? "unblock" : "block";
    try {
      const res = await api(`/customers/${customer.id}/${action}`, { method: "POST" });
      setRecord((prev) => prev ? { ...prev, customer: { ...prev.customer, is_blocked: res.is_blocked } } : prev);
      onCustomerUpdated?.({ ...customer, is_blocked: res.is_blocked });
    } catch (e) {
      setActionError(e?.message || (isAr ? "فشل تعديل حالة الحظر" : "Failed to update block state"));
    } finally {
      setTogglingBlock(false);
    }
  }

  // Add Tag
  async function handleAddTag(e) {
    setActionError("");
    e.preventDefault();
    const tagClean = newTag.trim();
    if (!tagClean || addingTag) return;
    setAddingTag(true);
    try {
      const added = await api(`/customers/${customer.id}/tags`, {
        method: "POST",
        body: { name: tagClean },
      });
      setRecord((prev) => ({
        ...prev,
        tags: [...(prev?.tags || []), added],
      }));
      setNewTag("");
    } catch (e) {
      setActionError(e?.message || (isAr ? "تعذر إضافة الوسم" : "Could not add tag"));
    } finally {
      setAddingTag(false);
    }
  }

  // Remove Tag
  async function handleRemoveTag(tagName) {
    setActionError("");
    try {
      await api(`/customers/${customer.id}/tags/${encodeURIComponent(tagName)}`, {
        method: "DELETE",
      });
      setRecord((prev) => ({
        ...prev,
        tags: (prev?.tags || []).filter((t) => t.name !== tagName),
      }));
    } catch (e) {
      setActionError(e?.message || (isAr ? "تعذر حذف الوسم" : "Could not remove tag"));
    }
  }

  // Add Internal Staff Note
  async function handleAddNote(e) {
    setActionError("");
    e.preventDefault();
    const noteClean = newNote.trim();
    if (!noteClean || addingNote) return;
    setAddingNote(true);
    try {
      const added = await api(`/customers/${customer.id}/notes`, {
        method: "POST",
        body: { body: noteClean },
      });
      setRecord((prev) => ({
        ...prev,
        notes: [added, ...(prev?.notes || [])],
        timeline: [
          {
            kind: "note",
            title: isAr ? "ملاحظة جديدة" : "New Note",
            subtitle: noteClean,
            at: new Date().toISOString(),
          },
          ...(prev?.timeline || []),
        ],
      }));
      setNewNote("");
    } catch (e) {
      setActionError(e?.message || (isAr ? "تعذر إضافة الملاحظة" : "Could not add note"));
    } finally {
      setAddingNote(false);
    }
  }

  // B-25: fix a wrong name/phone/email in place (PATCH exists server-side).
  async function handleSaveEdit(e) {
    e.preventDefault();
    if (savingEdit || !customer?.id) return;
    setSavingEdit(true);
    setActionError("");
    try {
      const saved = await api(`/customers/${customer.id}`, {
        method: "PATCH",
        body: {
          name: editForm.name.trim(),
          phone: editForm.phone.trim() || null,
          email: editForm.email.trim() || null,
        },
      });
      setRecord((prev) => (prev ? { ...prev, customer: { ...prev.customer, ...saved } } : prev));
      onCustomerUpdated?.({ ...customer, ...saved });
      setEditing(false);
    } catch (err) {
      setActionError(err?.status === 409
        ? (isAr ? "رقم الهاتف هذا مسجل لعميل آخر بالفعل." : "This phone number already belongs to another customer.")
        : (err?.message || (isAr ? "تعذر حفظ التعديلات." : "Could not save changes.")));
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleArchive() {
    if (archiving || !customer?.id) return;
    if (!window.confirm(isAr ? "أرشفة هذا العميل؟ هيختفي من القائمة، وسجل طلباته يفضل محفوظ." : "Archive this customer? They leave the list; their order history stays.")) return;
    setArchiving(true);
    setActionError("");
    try {
      await api(`/customers/${customer.id}/archive`, { method: "POST", body: {} });
      onCustomerUpdated?.({ ...customer, archived: true });
      onClose?.();
    } catch (err) {
      setActionError(err?.message || (isAr ? "تعذر أرشفة العميل." : "Could not archive the customer."));
    } finally {
      setArchiving(false);
    }
  }

  const waHref = !isBlocked ? whatsappHref(profile.phone) : null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50 backdrop-blur-xs" />
      <section
        ref={drawerRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="customer-profile-title"
        className="relative w-full max-w-2xl h-full bg-warning-soft/60 border-l border-border shadow-2xl flex flex-col overflow-hidden text-foreground"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <div className="sticky top-0 z-20 bg-warning-soft/60 px-4 py-4 sm:px-6 border-b border-border flex items-center justify-between shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-11 w-11 rounded-2xl bg-primary/10 text-primary grid place-items-center text-[15px] font-bold shrink-0">
              {customerInitials(profile.name)}
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-3">
                <h3 id="customer-profile-title" title={profile.name || undefined} className="font-display text-[17px] font-bold truncate">
                  {profile.name || (isAr ? "عميل غير مسمى" : "Unnamed Customer")}
                </h3>
                {isVip && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30">
                    <BadgeCheck className="h-3 w-3" /> {isAr ? "عميل مميز" : "Top customer"}
                  </span>
                )}
                {isBlocked ? (
                  <Badge tone="destructive">{isAr ? "محظور" : "Blocked"}</Badge>
                ) : (
                  <Badge tone="success">{isAr ? "نشط" : "Active"}</Badge>
                )}
              </div>
              <div className="text-[12px] text-muted-foreground truncate mt-0.5" dir="ltr">
                {profile.phone || profile.email || "—"}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {waHref && (
              <a
                href={waHref}
                target="_blank"
                rel="noreferrer"
                title={isAr ? "مراسلة عبر واتساب" : "Message on WhatsApp"}
                className="min-h-10 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[12px] font-medium flex items-center gap-3 transition-colors"
              >
                <MessageCircle className="h-3.5 w-3.5" />
                <span>{isAr ? "واتساب" : "WhatsApp"}</span>
              </a>
            )}
            <button
              type="button"
              disabled={togglingBlock}
              onClick={handleToggleBlock}
              title={isBlocked ? (isAr ? "إلغاء حظر العميل" : "Unblock customer") : (isAr ? "حظر العميل" : "Block customer")}
              className={cn(
                "min-h-10 px-2.5 rounded-lg border text-[12px] font-medium flex items-center gap-1 transition-colors",
                isBlocked
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/20"
                  : "border-destructive/30 bg-destructive/10 text-destructive hover:bg-destructive/20"
              )}
            >
              {isBlocked ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldAlert className="h-3.5 w-3.5" />}
              <span>{isBlocked ? (isAr ? "فك الحظر" : "Unblock") : (isAr ? "حظر" : "Block")}</span>
            </button>
            <button
              ref={closeRef}
              type="button"
              aria-label={isAr ? "إغلاق" : "Close"}
              onClick={onClose}
              className="h-10 w-10 grid place-items-center rounded-lg hover:bg-surface text-muted-foreground hover:text-foreground transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {actionError && (
          <div role="alert" className="mx-6 mt-3 flex items-start justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
            <span>{actionError}</span>
            <button type="button" aria-label={isAr ? "إغلاق" : "Close"} onClick={() => setActionError("")} className="shrink-0 hover:opacity-70">
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Quick KPI Strip — held whole while the 360 record loads: the lifetime value already
            comes from the list row, so showing it next to a 0-order count (or a real count next
            to a still-loading value) is the "spent with 0 orders" contradiction again.
            Gross / returns / net (B12): the net alone hid a fully returned sale ("spent EGP 0"
            with a 450 purchase and a 450 return nowhere), so the strip names the gross
            purchase, what came back, and the net that stayed. */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 px-6 py-3.5 bg-surface/40 border-b border-border text-center shrink-0" aria-busy={loading}>
          <div className="p-2 rounded-xl bg-warning-soft/60 border border-border/80">
            <div className="text-[11px] text-muted-foreground">{isAr ? "إجمالي المشتريات" : "Gross Purchases"}</div>
            <div className="font-display text-[15px] font-bold text-foreground tabular-nums mt-0.5">
              {loading ? <span role="status" aria-label={isAr ? "جارٍ تحميل بيانات العميل" : "Loading customer record"} className="mx-auto block h-4 w-14 animate-pulse rounded bg-surface"><span className="sr-only">{isAr ? "جارٍ التحميل…" : "Loading…"}</span></span> : error ? "—" : formatCurrency(gross)}
            </div>
            {!loading && refunded > 0 && (
              <div className="text-[11px] text-muted-foreground tabular-nums mt-0.5">
                {isAr ? "مرتجعات: " : "Returns: "}{formatCurrency(-refunded)}
              </div>
            )}
          </div>
          <div className="p-2 rounded-xl bg-warning-soft/60 border border-border/80">
            <div className="text-[11px] text-muted-foreground">{isAr ? "صافي الإنفاق" : "Net Spent"}</div>
            <div className="font-display text-[15px] font-bold text-foreground tabular-nums mt-0.5">
              {loading ? <span role="status" aria-label={isAr ? "جارٍ تحميل بيانات العميل" : "Loading customer record"} className="mx-auto block h-4 w-14 animate-pulse rounded bg-surface"><span className="sr-only">{isAr ? "جارٍ التحميل…" : "Loading…"}</span></span> : error ? "—" : formatCurrency(ltv)}
            </div>
            {!loading && refunded > 0 && (
              <div className="text-[11px] text-muted-foreground mt-0.5">
                {isAr ? "بعد المرتجعات" : "after returns"}
              </div>
            )}
          </div>
          <div className="p-2 rounded-xl bg-warning-soft/60 border border-border/80">
            <div className="text-[11px] text-muted-foreground">{isAr ? "عدد الطلبات" : "Total Orders"}</div>
            <div className="font-display text-[15px] font-bold text-foreground tabular-nums mt-0.5">
              {/* While the 360 record is still loading the order list is empty but the
                  lifetime value already came from the list row: printing 0 here next to
                  real spending is the "spent with 0 orders" contradiction. */}
              {loading ? <span role="status" aria-label={isAr ? "جارٍ تحميل بيانات العميل" : "Loading customer record"} className="mx-auto block h-4 w-14 animate-pulse rounded bg-surface"><span className="sr-only">{isAr ? "جارٍ التحميل…" : "Loading…"}</span></span> : error ? "—" : ordersCount}
            </div>
          </div>
          <div className="p-2 rounded-xl bg-warning-soft/60 border border-border/80">
            <div className="text-[11px] text-muted-foreground">{isAr ? "متوسط الطلب" : "Avg Order"}</div>
            <div className="font-display text-[15px] font-bold text-foreground tabular-nums mt-0.5">
              {loading ? <span role="status" aria-label={isAr ? "جارٍ تحميل بيانات العميل" : "Loading customer record"} className="mx-auto block h-4 w-14 animate-pulse rounded bg-surface"><span className="sr-only">{isAr ? "جارٍ التحميل…" : "Loading…"}</span></span> : error ? "—" : formatCurrency(aov)}
            </div>
          </div>
        </div>

        {/* Tabs Bar */}
        <div role="tablist" aria-label={isAr ? "أقسام سجل العميل" : "Customer record sections"} className="flex items-center gap-1 overflow-x-auto px-4 sm:px-6 border-b border-border bg-warning-soft/60 text-[13px] font-medium shrink-0 scrollbar-thin">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "account"}
            onClick={() => setActiveTab("account")}
            className={cn(
              "whitespace-nowrap py-3 px-3 border-b-2 transition-colors",
              activeTab === "account"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            {isAr ? "حساب العميل (دين/عربون)" : "Account (debt/deposit)"}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "overview"}
            onClick={() => setActiveTab("overview")}
            className={cn(
              "whitespace-nowrap py-3 px-3 border-b-2 transition-colors",
              activeTab === "overview"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            {isAr ? "نظرة عامة" : "Overview"}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "orders"}
            onClick={() => setActiveTab("orders")}
            className={cn(
              "whitespace-nowrap py-3 px-3 border-b-2 transition-colors flex items-center gap-3",
              activeTab === "orders"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            <span>{isAr ? "الطلبات" : "Orders"}</span>
            <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-surface font-semibold tabular-nums">{ordersCount}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "timeline"}
            onClick={() => setActiveTab("timeline")}
            className={cn(
              "whitespace-nowrap py-3 px-3 border-b-2 transition-colors",
              activeTab === "timeline"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            {isAr ? "النشاط" : "Activity"}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "insights"}
            onClick={() => setActiveTab("insights")}
            className={cn(
              "whitespace-nowrap py-3 px-3 border-b-2 transition-colors",
              activeTab === "insights"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            {isAr ? "أرقام العميل" : "Customer numbers"}
          </button>
        </div>

        {/* Tab Body */}
        <div className="flex-1 overflow-y-auto scrollbar-thin p-6 space-y-4">
          {activeTab === "account" && (
            <CustomerAccountPanel customerId={customer.id} customerName={profile.name} />
          )}

          {activeTab !== "account" && loading && (
            <div className="py-16 grid place-items-center text-muted-foreground gap-3">
              <Loader2 className="h-6 w-6 animate-spin text-primary" />
              <span className="text-[13px]">{isAr ? "جارٍ تحميل السجل الكامل للعميل…" : "Loading customer records…"}</span>
            </div>
          )}

          {activeTab !== "account" && error && (
            <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">
              <div className="flex items-center gap-3">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
              <button
                type="button"
                onClick={() => setRetryAttempt((a) => a + 1)}
                className="font-semibold underline shrink-0 hover:opacity-80"
              >
                {isAr ? "إعادة المحاولة" : "Retry"}
              </button>
            </div>
          )}

          {!loading && !error && (
            <>
              {/* TAB 1: OVERVIEW & IDENTITIES */}
              {activeTab === "overview" && (
                <div className="space-y-4">
                  <CustomerProfileExtras
                    key={customer.id}
                    customerId={customer.id}
                    profileExtra={profile.extra}
                    addresses={record?.addresses || []}
                  />
                  {/* Edit contact details (B-25) */}
                  <div className="rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4">
                    <div className="flex items-center justify-between gap-3">
                      <h4 className="text-[12.5px] font-semibold text-muted-foreground flex items-center gap-3">
                        <UserRound className="h-4 w-4" />
                        <span>{isAr ? "بيانات العميل" : "Customer details"}</span>
                      </h4>
                      {!editing && (
                        <button type="button" onClick={() => { setEditForm({ name: profile.name || "", phone: profile.phone || "", email: profile.email || "" }); setEditing(true); }} className="min-h-9 rounded-lg border border-border px-3 text-[12px] font-semibold hover:bg-surface">
                          {isAr ? "تعديل" : "Edit"}
                        </button>
                      )}
                    </div>
                    {editing ? (
                      <form onSubmit={handleSaveEdit} className="space-y-4">
                        <label className="block space-y-1">
                          <span className="text-[12px] text-muted-foreground">{isAr ? "الاسم" : "Name"} *</span>
                          <input required autoComplete="name" value={editForm.name} onChange={(e) => setEditForm((f) => ({ ...f, name: e.target.value }))} className="h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13px] outline-none focus:ring-2 focus:ring-primary/40" />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px] text-muted-foreground">{isAr ? "رقم الهاتف" : "Phone"}</span>
                          <input type="tel" inputMode="tel" autoComplete="tel" dir="ltr" value={editForm.phone} onChange={(e) => setEditForm((f) => ({ ...f, phone: e.target.value }))} className="h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13px] outline-none focus:ring-2 focus:ring-primary/40" />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[12px] text-muted-foreground">{isAr ? "البريد الإلكتروني" : "Email"}</span>
                          <input type="email" autoComplete="email" dir="ltr" value={editForm.email} onChange={(e) => setEditForm((f) => ({ ...f, email: e.target.value }))} className="h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13px] outline-none focus:ring-2 focus:ring-primary/40" />
                        </label>
                        <div className="flex justify-end gap-3">
                          <button type="button" disabled={savingEdit} onClick={() => setEditing(false)} className="min-h-10 rounded-xl border border-border px-4 text-[12.5px] font-medium hover:bg-surface disabled:opacity-50">{isAr ? "إلغاء" : "Cancel"}</button>
                          <button type="submit" disabled={savingEdit || !editForm.name.trim()} className="inline-flex min-h-10 items-center gap-3 rounded-xl bg-primary px-4 text-[12.5px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
                            {savingEdit && <Loader2 className="h-4 w-4 animate-spin" />}
                            {isAr ? "حفظ" : "Save"}
                          </button>
                        </div>
                      </form>
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <p className="text-[12.5px] text-muted-foreground">
                          {isAr ? "أرشفة العميل تخفيه من القائمة ويفضل سجل طلباته محفوظ." : "Archiving hides the customer from the list; order history stays."}
                        </p>
                        <button type="button" disabled={archiving} onClick={handleArchive} className="min-h-9 rounded-lg border border-destructive/30 bg-destructive/5 px-3 text-[12px] font-semibold text-destructive hover:bg-destructive/10 disabled:opacity-50">
                          {archiving ? (isAr ? "جارٍ الأرشفة…" : "Archiving…") : (isAr ? "أرشفة العميل" : "Archive customer")}
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Channels & Identities */}
                  <div className="rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4">
                    <h4 className="text-[12.5px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-3">
                      <MessageCircle className="h-4 w-4" />
                      <span>{isAr ? "قنوات التواصل" : "Contact channels"}</span>
                    </h4>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                      {profile.phone && (
                        <div className="flex items-center gap-3 p-2.5 rounded-xl border border-border/80 bg-surface/50">
                          <Phone className="h-4 w-4 text-emerald-500 shrink-0" />
                          <div className="min-w-0">
                            <div className="text-[11px] text-muted-foreground">{isAr ? "رقم الهاتف" : "Phone"}</div>
                            {telHref(profile.phone)
                              ? <a href={telHref(profile.phone)} className="block text-[13px] font-medium truncate hover:underline" dir="ltr">{profile.phone}</a>
                              : <div className="text-[13px] font-medium truncate" dir="ltr">{profile.phone}</div>}
                          </div>
                        </div>
                      )}
                      {profile.email && (
                        <div className="flex items-center gap-3 p-2.5 rounded-xl border border-border/80 bg-surface/50">
                          <Mail className="h-4 w-4 text-blue-500 shrink-0" />
                          <div className="min-w-0">
                            <div className="text-[11px] text-muted-foreground">{isAr ? "البريد الإلكتروني" : "Email"}</div>
                            <a href={`mailto:${profile.email}`} className="block text-[13px] font-medium truncate hover:underline" dir="ltr">{profile.email}</a>
                          </div>
                        </div>
                      )}
                      {identities.map((item) => (
                        <div key={item.id} className="flex items-center gap-3 p-2.5 rounded-xl border border-border/80 bg-surface/50">
                          <ChannelIcon channel={item.channel} className="h-4 w-4 shrink-0" />
                          <div className="min-w-0">
                            <div className="text-[11px] text-muted-foreground">{channelLabel(item.channel, isAr)}</div>
                            <div className="text-[13px] font-medium truncate" dir="auto">
                              {item.username ? `@${String(item.username).replace(/^@/, "")}` : (isAr ? "حساب مرتبط" : "Linked account")}
                            </div>
                          </div>
                        </div>
                      ))}
                      {!profile.phone && !profile.email && identities.length === 0 && (
                        <p className="text-[13px] text-muted-foreground italic col-span-2">
                          {isAr ? "لا توجد معرّفات قنوات مسجلة بعد." : "No channel identities recorded yet."}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Registration — moved out of the KPI strip (B12), which now spends
                      its four cells on gross / net / orders / average. */}
                  <div className="rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 flex items-center justify-between">
                    <span className="text-[12.5px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-3">
                      <Calendar className="h-4 w-4" />
                      <span>{isAr ? "تاريخ التسجيل" : "Customer Since"}</span>
                    </span>
                    <span className="text-[13px] font-semibold text-foreground">
                      {profile.created_at ? new Date(profile.created_at).toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US", { day: "numeric", month: "short", year: "numeric" }) : "—"}
                    </span>
                  </div>

                  {/* Customer Tags */}
                  <div className="rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4">
                    <h4 className="text-[12.5px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-3">
                      <Tag className="h-4 w-4" />
                      <span>{isAr ? "وسوم العميل" : "Customer Tags"}</span>
                    </h4>
                    <div className="flex flex-wrap gap-3 pt-1">
                      {tags.map((tag) => (
                        <span
                          key={tag.id || tag.name}
                          className="inline-flex items-center gap-3 px-3 py-1 rounded-lg text-[12px] font-medium bg-surface border border-border/80 text-foreground"
                        >
                          <span>{tag.name}</span>
                          <button
                            type="button"
                            onClick={() => { if (window.confirm(isAr ? `حذف وسم «${tag.name}»؟` : `Remove tag "${tag.name}"?`)) handleRemoveTag(tag.name); }}
                            title={isAr ? "حذف الوسم" : "Remove tag"}
                            aria-label={isAr ? `حذف وسم ${tag.name}` : `Remove tag ${tag.name}`}
                            className="grid h-7 w-7 place-items-center rounded-md hover:text-destructive text-muted-foreground"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </span>
                      ))}
                      {tags.length === 0 && (
                        <p className="text-[12.5px] text-muted-foreground italic">{isAr ? "لم تتم إضافة وسوم بعد." : "No tags yet."}</p>
                      )}
                    </div>
                    {/* Add Tag Form */}
                    <form onSubmit={handleAddTag} className="flex gap-3 pt-2">
                      <input
                        value={newTag}
                        onChange={(e) => setNewTag(e.target.value)}
                        placeholder={isAr ? "أضف وسماً (مثال: جملة، عميل مميز، دفع عند الاستلام)…" : "Add tag (e.g. VIP, Wholesale)…"}
                        className="flex-1 h-8 rounded-lg border border-border bg-surface px-3 text-[12.5px] outline-none focus:ring-2 focus:ring-primary/40"
                      />
                      <button
                        type="submit"
                        disabled={addingTag || !newTag.trim()}
                        className="h-8 px-3 rounded-lg bg-primary text-primary-foreground text-[12px] font-semibold hover:opacity-90 disabled:opacity-50 flex items-center gap-1 transition-opacity"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        <span>{isAr ? "إضافة" : "Add"}</span>
                      </button>
                    </form>
                  </div>

                  {/* Staff Internal Notes */}
                  <div className="rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4">
                    <h4 className="text-[12.5px] font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-3">
                      <FileText className="h-4 w-4" />
                      <span>{isAr ? "الملاحظات الداخلية للموظفين" : "Internal Staff Notes"}</span>
                    </h4>

                    {/* Add note composer */}
                    <form onSubmit={handleAddNote} className="space-y-4">
                      <textarea
                        rows={2}
                        value={newNote}
                        onChange={(e) => setNewNote(e.target.value)}
                        placeholder={isAr ? "أضف ملاحظة خاصة بالعميل (مرئية للموظفين فقط)…" : "Add private note about this customer…"}
                        className="w-full rounded-xl border border-border bg-surface p-3 text-[12.5px] outline-none focus:ring-2 focus:ring-primary/40 resize-none"
                      />
                      <div className="flex justify-end">
                        <button
                          type="submit"
                          disabled={addingNote || !newNote.trim()}
                          className="h-8 px-3.5 rounded-lg bg-primary text-primary-foreground text-[12px] font-semibold hover:opacity-90 disabled:opacity-50 flex items-center gap-3 transition-opacity"
                        >
                          <Send className="h-3 w-3" />
                          <span>{isAr ? "حفظ الملاحظة" : "Save Note"}</span>
                        </button>
                      </div>
                    </form>

                    {/* Notes List */}
                    <div className="space-y-4 pt-2">
                      {notes.map((note) => (
                        <div key={note.id} className="rounded-xl border border-border/80 bg-surface/50 p-3 text-[12.5px]">
                          <p className="text-foreground whitespace-pre-wrap">{note.body}</p>
                          <div className="text-[11px] text-muted-foreground mt-2 flex items-center justify-between">
                            <span>{formatDate(note.created_at, lang)}</span>
                            <span className="opacity-70">{isAr ? "ملاحظة موظف" : "Staff Note"}</span>
                          </div>
                        </div>
                      ))}
                      {notes.length === 0 && (
                        <p className="text-[12.5px] text-muted-foreground italic">{isAr ? "لا توجد ملاحظات داخلية مسجلة بعد." : "No internal notes yet."}</p>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 2: ORDERS & INVOICES */}
              {activeTab === "orders" && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between gap-3 flex-wrap">
                    <h4 className="text-[13px] font-semibold text-muted-foreground uppercase tracking-wider">
                      {isAr ? `الطلبات (${ordersCount})${orders.length < ordersCount ? ` — معروض ${orders.length}` : ""}` : `Orders (${ordersCount})${orders.length < ordersCount ? ` — showing ${orders.length}` : ""}`}
                    </h4>
                    {/* B12: the old header printed the NET as a bare "الإجمالي: EGP 0" next to
                        a 450 order with no explanation. The total is the same gross /
                        returns / net split the summary strip shows, labelled. */}
                    <span className="text-[12px] text-muted-foreground font-medium">
                      {isAr ? "إجمالي المشتريات: " : "Gross purchases: "}<strong className="text-foreground">{formatCurrency(gross)}</strong>
                      {refunded > 0 && (
                        <>
                          {" • "}{isAr ? "المرتجعات: " : "Returns: "}<strong className="text-foreground">{formatCurrency(-refunded)}</strong>
                        </>
                      )}
                      {" • "}{isAr ? "الصافي: " : "Net: "}<strong className="text-foreground">{formatCurrency(ltv)}</strong>
                    </span>
                  </div>

                  {orders.length === 0 && returns.length === 0 ? (
                    <div className="py-12 text-center rounded-2xl border border-dashed border-border p-6 space-y-4">
                      <Receipt className="h-8 w-8 mx-auto text-muted-foreground/60" />
                      <div className="text-[14px] font-semibold text-foreground">{isAr ? "لا توجد طلبات مسجلة بعد" : "No orders found"}</div>
                      <p className="text-[12px] text-muted-foreground">{isAr ? "الطلبات والمبيعات التي تتم عبر الكاشير أو القنوات ستظهر هنا تلقائياً." : "Orders from POS or conversation channels will appear here."}</p>
                    </div>
                  ) : (
                    <div className="space-y-4">
                      {orders.map((order) => (
                        <div
                          key={order.id}
                          className="rounded-xl border border-border rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <div className="flex items-center gap-3">
                                <span className="font-mono text-[14px] font-bold text-foreground">
                                  #{order.number || String(order.id).slice(0, 8)}
                                </span>
                                <Badge tone={order.status === "completed" || order.status === "paid" ? "success" : "muted"}>
                                  {orderStatusLabel(order.status, lang)}
                                </Badge>
                              </div>
                              <div className="text-[11.5px] text-muted-foreground mt-1 flex items-center gap-3">
                                <Calendar className="h-3.5 w-3.5" />
                                <span>{formatDate(order.created_at, lang)}</span>
                              </div>
                            </div>
                            <div className="text-right">
                              <div className="text-[15px] font-bold text-foreground tabular-nums">
                                {formatCurrency(Number(order.grand_total || order.total || 0))}
                              </div>
                              <div className="text-[11px] text-muted-foreground">
                                {order.items_count ? `${order.items_count} ${isAr ? "منتجات" : "items"}` : ""}
                              </div>
                            </div>
                          </div>

                          {/* Line items if available */}
                          {order.items && order.items.length > 0 && (
                            <div className="rounded-lg bg-surface/60 p-2.5 space-y-1 text-[12px]">
                              {order.items.map((it, idx) => (
                                <div key={idx} className="flex justify-between text-muted-foreground">
                                  <span>{it.quantity}x {it.name || it.product_name}</span>
                                  <span className="tabular-nums font-medium text-foreground">{formatCurrency(Number(it.total || 0))}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  {orders.length < ordersCount && (
                    <div className="text-center">
                      <button type="button" onClick={() => setOrdersLimit((n) => n + 50)} className="min-h-10 rounded-xl border border-border px-4 text-[12.5px] font-medium hover:bg-surface">
                        {isAr ? "تحميل طلبات أقدم" : "Load older orders"}
                      </button>
                    </div>
                  )}

                  {/* Returns (B12) — a return used to be invisible here: the history
                      listed the order only, so a fully returned sale read as "spent
                      EGP 0" with no purchase and no return. Return receipts carry
                      POS-RET- numbers; each names the order it came back from. */}
                  {returns.length > 0 && (
                    <div className="space-y-4 pt-2">
                      <h4 className="text-[13px] font-semibold text-muted-foreground uppercase tracking-wider">
                        {isAr ? `المرتجعات (${returns.length})` : `Returns (${returns.length})`}
                      </h4>
                      {returns.map((ret) => (
                        <div
                          key={ret.id}
                          className="rounded-xl border border-border rounded-2xl border border-border bg-warning-soft/60 shadow-card p-4 space-y-4"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <div>
                              <div className="flex items-center gap-3">
                                <span className="font-mono text-[14px] font-bold text-foreground">
                                  #{ret.number}
                                </span>
                                <Badge tone="muted">{isAr ? "مرتجع" : "Returned"}</Badge>
                              </div>
                              <div className="text-[11.5px] text-muted-foreground mt-1">
                                {isAr ? "مرتجع من الطلب " : "Return of order "}
                                <span className="font-mono">{ret.order_number}</span>
                              </div>
                              <div className="text-[11.5px] text-muted-foreground mt-1 flex items-center gap-3">
                                <Calendar className="h-3.5 w-3.5" />
                                <span>{formatDate(ret.created_at, lang)}</span>
                              </div>
                            </div>
                            <div className="text-right">
                              <div className="text-[15px] font-bold text-foreground tabular-nums">
                                {formatCurrency(-Number(ret.amount || 0))}
                              </div>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 3: ACTIVITY TIMELINE */}
              {activeTab === "timeline" && (
                <div className="space-y-4">
                  <h4 className="text-[13px] font-semibold text-muted-foreground">
                    {isAr ? `أحدث ${timeline.length} نشاط` : `Latest ${timeline.length} activities`}
                  </h4>

                  {timeline.length === 0 ? (
                    <p className="text-[13px] text-muted-foreground italic text-center py-10">
                      {isAr ? "لا توجد أنشطة مسجلة بعد لهذا العميل." : "No recorded activity yet."}
                    </p>
                  ) : (
                    <div className="relative border-s-2 border-border/80 ms-3 space-y-4 ps-4">
                      {timeline.map((event, index) => {
                        const Icon = EVENT_ICONS[event.kind] || Clock;
                        return (
                          <div key={`${event.kind}-${event.ref_id || event.at}-${index}`} className="relative group">
                            {/* Dot on line */}
                            <span className="absolute -start-[25px] top-1 h-6 w-6 rounded-full bg-warning-soft/60 border-2 border-primary text-primary grid place-items-center shadow-xs">
                              <Icon className="h-3 w-3" />
                            </span>
                            <div className="rounded-xl border border-border/80 rounded-2xl border border-border bg-warning-soft/60 shadow-card p-3 shadow-card hover:border-border transition-colors">
                              <div className="flex items-center justify-between gap-3">
                                <span className="text-[13px] font-semibold text-foreground">{event.title || event.kind}</span>
                                <span className="text-[11px] text-muted-foreground tabular-nums">{formatDate(event.at, lang)}</span>
                              </div>
                              {event.subtitle && (
                                <p className="text-[12px] text-muted-foreground mt-1 leading-relaxed">{event.subtitle}</p>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 4: REAL NUMBERS (B-08) — computed facts with definitions,
                  no canned "AI analysis", no invented preferred channel. */}
              {activeTab === "insights" && (
                <div className="space-y-4">
                  <p className="text-[12.5px] leading-relaxed text-muted-foreground">
                    {isAr
                      ? "أرقام محسوبة من سجل العميل الفعلي: الطلبات والمبالغ المحصّلة والمرتجعات كما هي مسجلة في النظام."
                      : "Numbers computed from this customer's actual record: orders, collected amounts and returns as recorded."}
                  </p>
                  <div className="grid grid-cols-2 gap-3 text-[13px]">
                    {[
                      { label: isAr ? "عدد الطلبات" : "Orders", value: ordersCount },
                      { label: isAr ? "إجمالي المشتريات (قبل المرتجعات)" : "Gross purchases (before returns)", value: formatCurrency(gross) },
                      { label: isAr ? "المرتجعات" : "Returns", value: formatCurrency(-refunded) },
                      { label: isAr ? "صافي الإنفاق (بعد المرتجعات)" : "Net spent (after returns)", value: formatCurrency(ltv) },
                      { label: isAr ? "متوسط قيمة الطلب" : "Average order value", value: ordersCount ? formatCurrency(aov) : "—" },
                      { label: isAr ? "مبلغ متبقٍ غير محصّل" : "Outstanding balance", value: formatCurrency(Number(record?.stats?.outstanding || 0)) },
                      { label: isAr ? "آخر طلب" : "Last order", value: record?.stats?.last_order_at ? formatDate(record.stats.last_order_at, lang) : "—" },
                      { label: isAr ? "آخر رسالة" : "Last message", value: record?.stats?.last_message_at ? formatDate(record.stats.last_message_at, lang) : "—" },
                      { label: isAr ? "عميل منذ" : "Customer since", value: profile.created_at ? formatDate(profile.created_at, lang) : "—" },
                      {
                        label: isAr ? "قنوات مرتبطة" : "Linked channels",
                        value: identities.length
                          ? [...new Set(identities.map((i) => channelLabel(i.channel, isAr)))].join("، ")
                          : (isAr ? "لا توجد" : "None"),
                      },
                    ].map((fact) => (
                      <div key={fact.label} className="p-3.5 rounded-xl border border-border bg-warning-soft/60">
                        <div className="text-[11.5px] text-muted-foreground">{fact.label}</div>
                        <div className="text-[14px] font-bold text-foreground mt-1 tabular-nums">{fact.value}</div>
                      </div>
                    ))}
                  </div>
                  {ordersCount === 0 && (
                    <p className="text-[12.5px] text-muted-foreground">
                      {isAr ? "لا توجد طلبات مسجلة لهذا العميل بعد، فلا توجد أرقام شراء لعرضها." : "No orders recorded for this customer yet, so there are no purchase numbers to show."}
                    </p>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </section>
    </div>
  );
}
