import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, btnPrimary,
  cardCls, channelAr, errorAr, fmtDate, fmtDay, useMarketingData,
} from "../shared";

const BLOCKER_AR = {
  // Both shadow blockers are the same fact for the merchant; naming
  // the trial mode twice (plus the schedule note) was the repeated
  // warning. They collapse to one phrase via the dedupe below.
  workspace_shadow: "الوضع التجريبي",
  workspace_off: "مساحة التسويق غير مفعّلة",
  publish_gate_shadow: "الوضع التجريبي",
  publish_gate_off: "بوابة النشر مغلقة",
};

/**
 * الجدولة — read model (slice D) + week-plan preparation/decisions.
 * Planned times are labelled as planned; nothing here schedules or
 * publishes for real while can_schedule_real is false.
 */
export default function SchedulingPage({ workspace, enabled, onActivity, reloadWorkspace }) {
  const [channel, setChannel] = React.useState("");
  const path = `/marketing/workspace/scheduling${channel ? `?channel=${channel}` : ""}`;
  const sched = useMarketingData(path, { enabled });
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [itemDecisions, setItemDecisions] = React.useState({});
  const [confirmRejectPlan, setConfirmRejectPlan] = React.useState(false);
  const plan = workspace?.week_plan;
  const profile = workspace?.profile;

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await Promise.all([sched.reload(), reloadWorkspace?.()]);
      onActivity?.();
    } catch (e) {
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  const data = sched.data;
  const items = data?.items || [];
  const byDay = new Map();
  for (const item of items) {
    const day = fmtDay(item.scheduled_at_local || item.scheduled_at);
    if (!byDay.has(day)) byDay.set(day, []);
    byDay.get(day).push(item);
  }
  const awaiting = data?.awaiting_schedule || {};

  return (
    <Page
      title="الجدولة"
      subtitle="المواعيد المخططة وسجلات النشر — الموعد المخطط ليس جدولة فعلية حتى يُفعَّل."
      actions={
        <div className="flex gap-1" role="group" aria-label="تصفية القناة">
          {[["", "الكل"], ["facebook", "فيسبوك"], ["instagram", "إنستجرام"]].map(([value, label]) => (
            <button key={value || "all"} type="button" aria-pressed={channel === value}
              disabled={sched.state === "loading"}
              onClick={() => setChannel(value)}
              className={channel === value ? btnPrimary : btnGhost}>
              {label}
            </button>
          ))}
        </div>
      }
    >
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}

      <DataState state={sched.state} error={sched.error} onRetry={sched.reload}
        emptyText="لا توجد مواعيد مخططة ولا سجلات نشر بعد. جهّز خطة الأسبوع من الأسفل أو اطلب منشورًا من المحادثة."
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">فتح المحادثة</Link>}>
        {data ? (
          <>
            {!data.can_schedule_real ? (
              <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm" role="note">
                {(data.schedule_blockers || []).length
                  ? `الجدولة الحقيقية مغلقة الآن: ${[...new Set(
                      data.schedule_blockers.map((b) => BLOCKER_AR[b] || "سبب غير معروف"),
                    )].join("، ")}.`
                  : data.schedule_note || "الجدولة الحقيقية مغلقة الآن."}
              </p>
            ) : null}

            {(data.conflicts || []).length > 0 ? (
              <Section title="تعارضات في المواعيد">
                <ul className="space-y-1 text-sm text-muted-foreground">
                  {data.conflicts.map((c, i) => (
                    <li key={i}>
                      {fmtDate(c.scheduled_at_local || c.scheduled_at)} — {channelAr(c.channel)}:{" "}
                      <bdi>{c.item_count}</bdi> عناصر في الموعد نفسه.
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}

            <Section title="المواعيد المخططة">
              {items.length === 0 ? (
                <EmptyLine>لا توجد مواعيد في هذه الفترة.</EmptyLine>
              ) : (
                <div className="space-y-3">
                  {[...byDay.entries()].map(([day, rows]) => (
                    <div key={day} className="space-y-1">
                      <h3 className="text-sm font-medium text-muted-foreground">{day}</h3>
                      <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                        {rows.map((item) => (
                          <li key={item.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                            <span className="font-medium">
                              {new Date(item.scheduled_at_local || item.scheduled_at)
                                .toLocaleTimeString("ar-EG", { hour: "numeric", minute: "2-digit" })}
                            </span>
                            <span>{channelAr(item.channel)}</span>
                            <Pill>{ar(item.status)}</Pill>
                            <span className="text-xs text-muted-foreground">{ar(item.scheduling_state)}</span>
                            {item.note ? <span className="text-muted-foreground" dir="auto">{item.note}</span> : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
            </Section>

            {(awaiting.approved_specs || []).length > 0 || (awaiting.items || []).length > 0 ? (
              <Section title="معتمد وبانتظار الجدولة">
                <p className="text-sm text-muted-foreground">
                  <bdi>{(awaiting.approved_specs || []).length}</bdi> منشور معتمد
                  {(awaiting.items_total ?? 0) > 0 ? <> و<bdi>{awaiting.items_total}</bdi> عنصر خطة</> : null}{" "}
                  بانتظار جدولة فعلية.{" "}
                  <Link className="underline" to="/brand-marketing/review">افتح مراجعة المحتوى</Link>
                </p>
              </Section>
            ) : null}

            {(data.publish_records || []).length > 0 ? (
              <Section title="سجلات النشر">
                <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                  {data.publish_records.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                      <span>{channelAr(r.platform)}</span>
                      <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status)}</Pill>
                      <span className="text-muted-foreground">{fmtDate(r.scheduled_at)}</span>
                      {r.provider_permalink ? (
                        <a className="underline" href={r.provider_permalink} target="_blank" rel="noreferrer">رابط المنشور</a>
                      ) : null}
                    </li>
                  ))}
                </ul>
                {(data.publish_records || []).some((r) => r.status === "ambiguous") ? (
                  <p className="text-sm text-amber-700 dark:text-amber-300" role="alert">
                    يوجد نشر نتيجته غير مؤكدة: لا تُعد النشر، وانتظر التحقق من المنصة أولًا.
                  </p>
                ) : null}
              </Section>
            ) : null}
          </>
        ) : null}
      </DataState>

      {/* Week-plan controls wait for the scheduling read: showing the
          plan and its prepare button under a loading/error state
          presented stale workspace data as this page's answer. */}
      {sched.state === "ready" || sched.state === "empty" ? (
      <Section
        title="خطة الأسبوع"
        action={
          <button type="button" className={btnPrimary} disabled={busy || !profile}
            title={!profile ? "فعّل التسويق أولًا من النظرة العامة" : undefined}
            onClick={() => act(() => api("/marketing/workspace/week-plan", { method: "POST" }))}>
            جهّز خطة الأسبوع
          </button>
        }
      >
        {!plan ? (
          <EmptyLine>لا توجد خطة أسبوع بعد. جهّزها وهنرتب منتجاتك الجاهزة على أيام الأسبوع للمراجعة.</EmptyLine>
        ) : (
          <div className={cardCls}>
            <p className="text-sm text-muted-foreground">
              أسبوع يبدأ {fmtDay(plan.week_start)} — الحالة: {ar(plan.status)}
            </p>
            {plan.items.length === 0 ? (
              <EmptyLine cta={<Link className={btnGhost} to="/cashier/products/new">إضافة منتج جاهز</Link>}>
                الخطة فارغة لعدم وجود منتجات جاهزة للتسويق بعد، ولن نوافق على خطة فارغة.
              </EmptyLine>
            ) : (
              <ul className="space-y-2">
                {plan.items.map((item) => {
                  const p = item.preview || {};
                  const hasPreview = Boolean(p.product_title || p.headline || p.caption);
                  return (
                  <li key={item.id} className="space-y-2 rounded-xl border border-border p-3 text-sm">
                    <div className="flex flex-wrap items-center gap-3">
                      {p.image_url && /^https?:/.test(p.image_url) ? (
                        <img src={p.image_url} alt={p.product_title || "صورة المنتج"}
                          className="h-16 w-16 shrink-0 rounded-xl border border-border object-cover" />
                      ) : (
                        <span className="grid h-16 w-16 shrink-0 place-items-center rounded-xl border border-dashed border-border px-1 text-center text-[11px] text-muted-foreground">
                          لا توجد صورة
                        </span>
                      )}
                      <div className="min-w-0 flex-1 space-y-1">
                        <p className="font-medium text-foreground" dir="auto">
                          {p.headline || p.product_title || "عنصر دون معاينة"}
                        </p>
                        {p.caption ? (
                          <p className="whitespace-pre-line text-muted-foreground" dir="auto">{p.caption}</p>
                        ) : null}
                        <p className="flex flex-wrap gap-x-3 text-muted-foreground">
                          {p.product_title && p.headline ? <span dir="auto">{p.product_title}</span> : null}
                          {p.price != null ? <span>السعر <bdi>{p.price}</bdi> {p.currency || ""}</span> : null}
                          {p.stock_count != null ? <span>المخزون <bdi>{p.stock_count}</bdi></span> : null}
                          <span>{fmtDate(item.scheduled_at)}</span>
                          <span>{channelAr(item.channel)}</span>
                        </p>
                      </div>
                      <Pill>{ar(item.status)}</Pill>
                    </div>
                    {!item.account_id ? <span className="text-muted-foreground">لا يوجد حساب مرتبط</span> : null}
                    {item.note ? <span className="text-muted-foreground" dir="auto">{item.note}</span> : null}
                    {plan.status === "in_review" && item.status === "planned" && !hasPreview ? (
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="text-muted-foreground">
                          معاينة العنصر غير متاحة، فلن نوافق عليه من هنا.
                        </span>
                        <Link className={btnGhost} to="/brand-marketing/review">
                          افتح مراجعة المحتوى
                        </Link>
                      </span>
                    ) : null}
                    {plan.status === "in_review" && item.status === "planned" && hasPreview ? (
                      <span className="flex gap-1" role="group" aria-label="قرار العنصر">
                        <button type="button"
                          className={itemDecisions[item.id] === "approved" ? btnPrimary : btnGhost}
                          aria-pressed={itemDecisions[item.id] === "approved"}
                          onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "approved" }))}>
                          أوافق على العنصر
                        </button>
                        <button type="button"
                          className={itemDecisions[item.id] === "rejected" ? btnPrimary : btnGhost}
                          aria-pressed={itemDecisions[item.id] === "rejected"}
                          onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "rejected" }))}>
                          ارفض العنصر
                        </button>
                      </span>
                    ) : null}
                  </li>
                  );
                })}
              </ul>
            )}
            {plan.status === "in_review" && plan.items.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                <button type="button" className={btnPrimary} disabled={busy}
                  onClick={() => act(() => api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                    method: "POST",
                    body: { decision: "approved", item_decisions: itemDecisions },
                  }))}>
                  إرسال قرارات العناصر
                </button>
                {confirmRejectPlan ? (
                  <>
                    <button type="button" className={btnPrimary} disabled={busy}
                      onClick={() => {
                        setConfirmRejectPlan(false);
                        act(() => api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                          method: "POST", body: { decision: "rejected" },
                        }));
                      }}>
                      نعم، ارفض الخطة كلها
                    </button>
                    <button type="button" className={btnGhost} onClick={() => setConfirmRejectPlan(false)}>لا، عودة</button>
                  </>
                ) : (
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => setConfirmRejectPlan(true)}>ارفض الخطة</button>
                )}
              </div>
            ) : null}
            <p className="text-xs text-muted-foreground">
              موافقة الخطة ليست موافقة نشر: كل منشور يمر على معاينته وموافقتك منفردًا.
            </p>
          </div>
        )}
      </Section>
      ) : null}
    </Page>
  );
}
