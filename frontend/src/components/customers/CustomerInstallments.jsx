import React, { useEffect, useState } from "react";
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

export default function CustomerInstallments({ customerId, owesCents, canManage, reloadTick }) {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [plans, setPlans] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const [total, setTotal] = useState("");
  const [count, setCount] = useState("3");
  const [cadence, setCadence] = useState("monthly");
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
    if (busy) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const plan = await api(`/customer-accounts/${customerId}/installments`, {
        method: "POST",
        body: { total: total.trim(), count: Number(count), cadence, first_due: firstDue },
      });
      setPlans((prev) => [plan, ...(prev || [])]);
      setTotal("");
      setNotice(isAr ? "تم إنشاء جدول الأقساط" : "Installment schedule created");
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر إنشاء الجدول" : "Could not create the schedule"));
    } finally { setBusy(false); }
  }

  async function cancelPlan(plan) {
    const reason = window.prompt(isAr ? "سبب إلغاء الجدول؟" : "Reason for cancelling?");
    if (!reason?.trim() || busy) return;
    setBusy(true); setError(null);
    try {
      const updated = await api(`/customer-accounts/installment-plans/${plan.id}/cancel`, {
        method: "POST", body: { reason: reason.trim() },
      });
      setPlans((prev) => (prev || []).map((p) => (p.id === plan.id ? updated : p)));
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر الإلغاء" : "Could not cancel"));
    } finally { setBusy(false); }
  }

  async function remind(row) {
    if (busy) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const answer = await api(`/customer-accounts/installments/${row.id}/remind?lang=${lang}`, {
        method: "POST",
      });
      setNotice(isAr ? "تم تسجيل التذكير — سيُفتح واتساب لترسله بنفسك" : "Reminder logged — WhatsApp opens for you to send it");
      window.open(answer.whatsapp_url, "_blank", "noreferrer");
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر التذكير" : "Could not prepare the reminder"));
    } finally { setBusy(false); }
  }

  const active = (plans || []).filter((p) => !p.cancelled);
  return (
    <section className="rounded-2xl border border-border bg-warning-soft/60 p-4 shadow-2xs">
      <h5 className="flex items-center gap-2 text-[15px] font-bold">
        <CalendarClock className="h-4 w-4" />
        {isAr ? "جدول الأقساط" : "Installment schedule"}
      </h5>
      {notice && <p role="status" className="mt-2 text-[12.5px] text-success">{notice}</p>}
      {error && <p role="alert" className="mt-2 text-[12.5px] text-destructive">{error}</p>}
      {plans === null && !error && (
        <p role="status" className="mt-2 flex items-center gap-2 text-[12.5px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />{isAr ? "جارٍ التحميل…" : "Loading…"}
        </p>
      )}
      {plans !== null && active.length === 0 && (
        <p className="mt-1 text-[12.5px] text-muted-foreground">
          {isAr
            ? "لا يوجد جدول أقساط. الجدول بيقسّم الدين الحالي على مواعيد استحقاق، والسداد بيتحسب على أقدم قسط الأول."
            : "No schedule yet. A schedule splits the current debt over due dates; payments cover the oldest installment first."}
        </p>
      )}
      {(plans || []).map((plan) => (
        <div key={plan.id} className="mt-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            <span className="font-semibold">
              {formatCurrency(Number(plan.total))} · {plan.installments.length}{" "}
              {isAr ? (plan.cadence === "weekly" ? "أسبوعي" : "شهري") : plan.cadence}
              {plan.cancelled ? (isAr ? " · ملغي" : " · cancelled") : ""}
            </span>
            {canManage && !plan.cancelled && (
              <button type="button" disabled={busy} onClick={() => cancelPlan(plan)}
                className="font-medium text-destructive hover:underline disabled:opacity-50">
                {isAr ? "إلغاء الجدول" : "Cancel schedule"}
              </button>
            )}
          </div>
          <ul className="mt-1 divide-y divide-border/60">
            {plan.installments.map((row) => {
              const label = STATE_LABELS[row.state] || STATE_LABELS.upcoming;
              return (
                <li key={row.id} className="flex flex-wrap items-center gap-2 py-1.5 text-[12.5px]">
                  <span className="w-6 tabular-nums text-muted-foreground">{row.seq_no}</span>
                  <span className="tabular-nums" dir="ltr">{row.due_date}</span>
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
                  {["overdue", "due_today", "upcoming", "partial"].includes(row.state) && (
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
            <span className="text-[11.5px] font-medium text-muted-foreground">{isAr ? "إجمالي الجدول" : "Schedule total"}</span>
            <input value={total} onChange={(e) => setTotal(e.target.value)} required inputMode="decimal" dir="ltr"
              placeholder={String(owesCents / 100)}
              className="mt-1 h-9 w-32 rounded-lg border border-border bg-surface px-2.5 text-[13px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <label className="block">
            <span className="text-[11.5px] font-medium text-muted-foreground">{isAr ? "عدد الأقساط" : "Installments"}</span>
            <input value={count} onChange={(e) => setCount(e.target.value)} required type="number" min="1" max="60" dir="ltr"
              className="mt-1 h-9 w-20 rounded-lg border border-border bg-surface px-2.5 text-[13px] tabular-nums outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <label className="block">
            <span className="text-[11.5px] font-medium text-muted-foreground">{isAr ? "التكرار" : "Cadence"}</span>
            <select value={cadence} onChange={(e) => setCadence(e.target.value)}
              className="mt-1 h-9 rounded-lg border border-border bg-surface px-2.5 text-[13px] outline-none focus:ring-2 focus:ring-primary/40">
              <option value="monthly">{isAr ? "شهري" : "Monthly"}</option>
              <option value="weekly">{isAr ? "أسبوعي" : "Weekly"}</option>
            </select>
          </label>
          <label className="block">
            <span className="text-[11.5px] font-medium text-muted-foreground">{isAr ? "أول استحقاق" : "First due"}</span>
            <input value={firstDue} onChange={(e) => setFirstDue(e.target.value)} required type="date" dir="ltr"
              className="mt-1 h-9 rounded-lg border border-border bg-surface px-2.5 text-[13px] outline-none focus:ring-2 focus:ring-primary/40" />
          </label>
          <button type="submit" disabled={busy}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-primary px-3.5 text-[12.5px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
            {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {isAr ? "إنشاء الجدول" : "Create schedule"}
          </button>
        </form>
      )}
    </section>
  );
}
