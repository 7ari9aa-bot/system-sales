import React, { useEffect, useRef, useState } from "react";
import { CalendarClock, Loader2, MessageCircle } from "lucide-react";
import { formatCurrency } from "@/lib/regional";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * جدول الأقساط داخل سجل العميل: schedule against existing debt, payments
 * allocate oldest-due first on the server. Reminders are explicit: the
 * button asks the server (consent check + audit log) and only then opens
 * WhatsApp prefilled for the human to send — nothing auto-sends.
 */
const STATE_LABELS = {
  paid: { ar: "مسدد", en: "Paid", tone: "text-success" },
  partial: { ar: "مسدد جزئياً", en: "Partly paid", tone: "text-warning" },
  overdue: { ar: "متأخر", en: "Overdue", tone: "text-destructive" },
  due_today: { ar: "مستحق اليوم", en: "Due today", tone: "text-warning" },
  upcoming: { ar: "قادم", en: "Upcoming", tone: "text-muted-foreground" },
  cancelled: { ar: "ملغي", en: "Cancelled", tone: "text-muted-foreground" },
};

export default function CustomerInstallments({ customerId, owesCents, canManage, canRemind = false, reloadTick }) {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [plans, setPlans] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [reminderUrl, setReminderUrl] = useState(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const customerIdRef = useRef(customerId);
  customerIdRef.current = customerId;
  const stillThisCustomer = (id) => customerIdRef.current === id;
  const [total, setTotal] = useState("");
  const [count, setCount] = useState("3");
  const [cadence, setCadence] = useState("monthly");
  const [cancellingPlan, setCancellingPlan] = useState(null);
  const [cancelReason, setCancelReason] = useState("");
  const [firstDue, setFirstDue] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 30);
    return d.toISOString().slice(0, 10);
  });

  useEffect(() => {
    let alive = true;
    api(`/customer-accounts/${customerId}/installments`)
      .then((rows) => alive && setPlans(Array.isArray(rows) ? rows : []))
      .catch((e) => alive && setError(e?.message || (isAr ? "تعذر تحميل الأقساط" : "Could not load installments")));
    return () => { alive = false; };
  }, [customerId, reloadTick, isAr]);

  async function createPlan(e) {
    e.preventDefault();
    if (busyRef.current) return;
    const forId = customerId;
    busyRef.current = true;
    setBusy(true); setError(null); setNotice(null);
    try {
      const plan = await api(`/customer-accounts/${forId}/installments`, {
        method: "POST",
        body: { total: total.trim(), count: Number(count), cadence, first_due: firstDue },
      });
      if (!stillThisCustomer(forId)) return;
      setPlans((prev) => [plan, ...(prev || [])]);
      setTotal("");
      setNotice(isAr ? "تم إنشاء جدول الأقساط" : "Installment schedule created");
    } catch (err) {
      if (stillThisCustomer(forId)) setError(err?.message || (isAr ? "تعذر إنشاء الجدول" : "Could not create the schedule"));
    } finally { busyRef.current = false; setBusy(false); }
  }

  // Cancelling asks for the reason in a real dialog (focus, Escape,
  // Arabic) — never a native browser prompt.
  async function cancelPlan(e) {
    e.preventDefault();
    const plan = cancellingPlan;
    if (!plan || !cancelReason.trim() || busyRef.current) return;
    const forId = customerId;
    busyRef.current = true;
    setBusy(true); setError(null);
    try {
      const updated = await api(`/customer-accounts/installment-plans/${plan.id}/cancel`, {
        method: "POST", body: { reason: cancelReason.trim() },
      });
      if (!stillThisCustomer(forId)) return;
      setPlans((prev) => (prev || []).map((p) => (p.id === plan.id ? updated : p)));
      setCancellingPlan(null);
      setCancelReason("");
      setNotice(isAr ? "تم إلغاء جدول الأقساط" : "Installment schedule cancelled");
    } catch (err) {
      if (stillThisCustomer(forId)) setError(err?.message || (isAr ? "تعذر الإلغاء" : "Could not cancel"));
    } finally { busyRef.current = false; setBusy(false); }
  }

  useEffect(() => {
    if (!cancellingPlan) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape" && !busy) setCancellingPlan(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [cancellingPlan, busy]);

  async function remind(row) {
    if (busyRef.current || !canRemind) return;
    const forId = customerId;
    busyRef.current = true;
    setBusy(true); setError(null); setNotice(null); setReminderUrl(null);
    try {
      const answer = await api(`/customer-accounts/installments/${row.id}/remind?lang=${lang}`, {
        method: "POST",
      });
      // Switched customer mid-request: never open the previous customer's
      // WhatsApp link over the new profile.
      if (!stillThisCustomer(forId)) return;
      // Success is claimed only after WhatsApp actually opened. The
      // reminder is logged server-side either way, so a blocked popup
      // gets an honest error plus the link to open by hand — never a
      // green "done" over a window that never appeared.
      setReminderUrl(answer.whatsapp_url || null);
      const opened = answer.whatsapp_url
        ? window.open(answer.whatsapp_url, "_blank", "noreferrer")
        : null;
      if (opened) {
        setNotice(isAr ? "تم تسجيل التذكير وفتح واتساب — راجع الرسالة وأرسلها بنفسك" : "Reminder logged and WhatsApp opened — review and send it yourself");
      } else {
        setError(isAr
          ? "تم تسجيل التذكير لكن المتصفح منع فتح واتساب — افتحه من الرابط تحت."
          : "Reminder logged, but the browser blocked WhatsApp from opening — use the link below.");
      }
      // last_reminder_at moved server-side; show it without a reload.
      setPlans((prev) => (prev || []).map((plan) => ({
        ...plan,
        installments: plan.installments.map((r) => (
          r.id === row.id ? { ...r, last_reminder_at: new Date().toISOString() } : r
        )),
      })));
    } catch (err) {
      if (stillThisCustomer(forId)) setError(err?.message || (isAr ? "تعذر التذكير" : "Could not prepare the reminder"));
    } finally { busyRef.current = false; setBusy(false); }
  }

  const active = (plans || []).filter((p) => !p.cancelled);
  return (
    <section className="rounded-xl border border-border bg-card p-4">
      <h5 className="flex items-center gap-2 text-[16px] font-bold">
        <CalendarClock className="h-4 w-4" />
        {isAr ? "جدول الأقساط" : "Installment schedule"}
      </h5>
      {notice && <p role="status" className="mt-2 text-[14px] text-success">{notice}</p>}
      {error && <p role="alert" className="mt-2 text-[14px] text-destructive">{error}</p>}
      {reminderUrl && (
        <p className="mt-1 text-[14px]">
          <a href={reminderUrl} target="_blank" rel="noreferrer" className="font-semibold text-success underline hover:opacity-80">
            {isAr ? "فتح واتساب بالرسالة الجاهزة" : "Open WhatsApp with the prepared message"}
          </a>
        </p>
      )}
      {plans === null && !error && (
        <p role="status" className="mt-2 flex items-center gap-2 text-[14px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" />{isAr ? "جارٍ التحميل…" : "Loading…"}
        </p>
      )}
      {plans !== null && active.length === 0 && (
        <p className="mt-1 text-[14px] text-muted-foreground">
          {isAr
            ? "لا يوجد جدول أقساط. يقسّم الجدول الدين الحالي على مواعيد استحقاق، ويُحتسب السداد على أقدم قسط أولاً."
            : "No schedule yet. A schedule splits the current debt over due dates; payments cover the oldest installment first."}
        </p>
      )}
      {(plans || []).map((plan) => (
        <div key={plan.id} className="mt-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[14px]">
            <span className="font-semibold">
              {formatCurrency(Number(plan.total))} · {plan.installments.length}{" "}
              {isAr ? (plan.cadence === "weekly" ? "أسبوعي" : "شهري") : plan.cadence}
              {plan.cancelled ? (isAr ? " · ملغي" : " · cancelled") : ""}
            </span>
            {canManage && !plan.cancelled && (
              <button type="button" disabled={busy} onClick={() => { setCancelReason(""); setCancellingPlan(plan); }}
                className="font-medium text-destructive hover:underline disabled:opacity-50">
                {isAr ? "إلغاء الجدول" : "Cancel schedule"}
              </button>
            )}
          </div>
          <ul className="mt-1 divide-y divide-border/60">
            {plan.installments.map((row) => {
              const label = STATE_LABELS[row.state] || STATE_LABELS.upcoming;
              return (
                <li key={row.id} className="flex flex-wrap items-center gap-2 py-1.5 text-[14px]">
                  <span className="w-6 tabular-nums text-muted-foreground">{row.seq_no}</span>
                  <span className="tabular-nums">
                    {new Date(`${row.due_date}T12:00:00`).toLocaleDateString(
                      isAr ? "ar-EG-u-nu-latn" : "en-US",
                      { day: "numeric", month: "long", year: "numeric", timeZone: "Africa/Cairo" },
                    )}
                  </span>
                  <span className="font-semibold tabular-nums">{formatCurrency(Number(row.amount))}</span>
                  {Number(row.paid_amount) > 0 && row.state !== "paid" && (
                    <span className="text-muted-foreground">
                      {isAr ? `سُدِّد ${formatCurrency(Number(row.paid_amount))}` : `${formatCurrency(Number(row.paid_amount))} paid`}
                    </span>
                  )}
                  <span className={cn("font-semibold", label.tone)}>{isAr ? label.ar : label.en}</span>
                  {row.last_reminder_at && (
                    <span className="text-muted-foreground">
                      {isAr ? "آخر تذكير" : "Last reminder"}{" "}
                      <span className="tabular-nums" dir="ltr">
                        {new Date(row.last_reminder_at).toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US")}
                      </span>
                    </span>
                  )}
                  {canRemind && ["overdue", "due_today", "upcoming", "partial"].includes(row.state) && (
                    <button type="button" disabled={busy} onClick={() => remind(row)}
                      className="ms-auto inline-flex min-h-8 items-center gap-1 rounded-lg bg-success/10 px-2.5 font-semibold text-success hover:bg-success/20 disabled:opacity-50">
                      <MessageCircle className="h-3.5 w-3.5" />
                      {isAr ? "تذكير واتساب" : "WhatsApp reminder"}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {canManage && owesCents > 0 && (
        <form onSubmit={createPlan} className="mt-3 flex flex-wrap items-end gap-2 border-t border-border/60 pt-3">
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "إجمالي الجدول" : "Schedule total"}</span>
            <input value={total} onChange={(e) => setTotal(e.target.value)} required inputMode="decimal" dir="ltr"
              placeholder={String(owesCents / 100)}
              className="mt-1 h-9 w-32 rounded-lg border border-border bg-card px-2.5 text-[14px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "عدد الأقساط" : "Installments"}</span>
            <input value={count} onChange={(e) => setCount(e.target.value)} required type="number" min="1" max="60" dir="ltr"
              className="mt-1 h-9 w-20 rounded-lg border border-border bg-card px-2.5 text-[14px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "التكرار" : "Cadence"}</span>
            <select value={cadence} onChange={(e) => setCadence(e.target.value)}
              className="mt-1 h-9 rounded-lg border border-border bg-card px-2.5 text-[14px] outline-none focus:ring-2 focus:ring-primary/40">
              <option value="monthly">{isAr ? "شهري" : "Monthly"}</option>
              <option value="weekly">{isAr ? "أسبوعي" : "Weekly"}</option>
            </select>
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "أول استحقاق" : "First due"}</span>
            <input value={firstDue} onChange={(e) => setFirstDue(e.target.value)} required type="date" dir="ltr"
              className="mt-1 h-9 rounded-lg border border-border bg-card px-2.5 text-[14px] outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <button type="submit" disabled={busy}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-primary px-3.5 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
            {busy && <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" />}
            {isAr ? "إنشاء الجدول" : "Create schedule"}
          </button>
        </form>
      )}
      {cancellingPlan && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/50" onClick={() => !busy && setCancellingPlan(null)} />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="cancel-plan-title"
            className="relative w-full max-w-md space-y-3 rounded-xl border border-border bg-card p-5 shadow-2xl"
          >
            <h3 id="cancel-plan-title" className="text-[16px] font-semibold leading-6">
              {isAr ? "إلغاء جدول الأقساط" : "Cancel installment schedule"}
            </h3>
            <p className="text-[14px] text-muted-foreground">
              {isAr
                ? "يوقف الإلغاء الجدول فقط، ويبقى الدين كما هو في حساب العميل. اكتب السبب ليظهر في سجل العمليات."
                : "Cancelling stops the schedule only; the debt itself stays on the account. The reason lands in the operations log."}
            </p>
            <form onSubmit={cancelPlan} className="space-y-3">
              <label className="block">
                <span className="text-[12px] font-medium text-muted-foreground">
                  {isAr ? "سبب الإلغاء" : "Reason"} *
                </span>
                <input
                  autoFocus
                  value={cancelReason}
                  onChange={(e) => setCancelReason(e.target.value)}
                  required
                  maxLength={500}
                  placeholder={isAr ? "مثال: اتفقنا على سداد كامل آخر الشهر" : "e.g. Agreed to settle in full"}
                  className="mt-1 h-9 w-full rounded-lg border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
                />
              </label>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setCancellingPlan(null)}
                  className="h-9 rounded-lg border border-border bg-card px-4 text-[14px] font-semibold hover:bg-surface disabled:opacity-50"
                >
                  {isAr ? "رجوع" : "Back"}
                </button>
                <button
                  type="submit"
                  disabled={busy || !cancelReason.trim()}
                  className="inline-flex h-9 items-center gap-2 rounded-lg bg-destructive px-4 text-[14px] font-semibold text-destructive-foreground hover:opacity-90 disabled:opacity-50"
                >
                  {busy && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
                  {isAr ? "إلغاء الجدول" : "Cancel schedule"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </section>
  );
}
