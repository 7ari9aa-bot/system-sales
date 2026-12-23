import React from "react";
import { bm, useBmLang } from "../i18n";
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
const BLOCKER_EN = {
  workspace_shadow: "Trial mode",
  workspace_off: "Marketing workspace not activated",
  publish_gate_shadow: "Trial mode",
  publish_gate_off: "Publishing gate is closed",
};

/**
 * الجدولة — read model (slice D) + week-plan preparation/decisions.
 * Planned times are labelled as planned; nothing here schedules or
 * publishes for real while can_schedule_real is false.
 */
export default function SchedulingPage({ workspace, enabled, onActivity, reloadWorkspace }) {
  const lang = useBmLang();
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
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  const data = sched.data;
  const items = data?.items || [];
  const byDay = new Map();
  for (const item of items) {
    const day = fmtDay(item.scheduled_at_local || item.scheduled_at, lang);
    if (!byDay.has(day)) byDay.set(day, []);
    byDay.get(day).push(item);
  }
  const awaiting = data?.awaiting_schedule || {};

  return (
    <Page
      title={bm(lang, "الجدولة", "Scheduling")}
      subtitle={bm(lang, "المواعيد المخططة وسجلات النشر — الموعد المخطط ليس جدولة فعلية حتى يُفعَّل.", "Planned times and publishing records — a planned time is not real scheduling until it is activated.")}
      actions={
        <div className="flex gap-1" role="group" aria-label={bm(lang, "تصفية القناة", "Filter by channel")}>
          {[["", bm(lang, "الكل", "All")], ["facebook", bm(lang, "فيسبوك", "Facebook")], ["instagram", bm(lang, "إنستجرام", "Instagram")]].map(([value, label]) => (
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
        emptyText={bm(lang, "لا توجد مواعيد مخططة ولا سجلات نشر بعد. جهّز خطة الأسبوع من الأسفل أو اطلب منشورًا من المحادثة.", "No planned times or publishing records yet. Prepare the week plan below or request a post from the chat.")}
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">{bm(lang, "فتح المحادثة", "Open the chat")}</Link>}>
        {data ? (
          <>
            {!data.can_schedule_real ? (
              <p className="rounded-xl border border-warning/40 bg-warning/10 px-3 py-2 text-sm" role="note">
                {(data.schedule_blockers || []).length
                  ? bm(lang,
                      `الجدولة الحقيقية مغلقة الآن: ${[...new Set(
                        data.schedule_blockers.map((b) => BLOCKER_AR[b] || "سبب غير معروف"),
                      )].join("، ")}.`,
                      `Real scheduling is closed right now: ${[...new Set(
                        data.schedule_blockers.map((b) => BLOCKER_EN[b] || "Unknown reason"),
                      )].join(", ")}.`)
                  : data.schedule_note || bm(lang, "الجدولة الحقيقية مغلقة الآن.", "Real scheduling is closed right now.")}
              </p>
            ) : null}

            {(data.conflicts || []).length > 0 ? (
              <Section title={bm(lang, "تعارضات في المواعيد", "Time conflicts")}>
                <ul className="space-y-1 text-sm text-muted-foreground">
                  {data.conflicts.map((c, i) => (
                    <li key={i}>
                      {fmtDate(c.scheduled_at_local || c.scheduled_at, lang)} — {channelAr(c.channel, lang)}:{" "}
                      <bdi>{c.item_count}</bdi> {bm(lang, "عناصر في الموعد نفسه.", "items at the same time.")}
</li>
                  ))}
                </ul>
              </Section>
            ) : null}

            <Section title={bm(lang, "المواعيد المخططة", "Planned times")}>
              {items.length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد مواعيد في هذه الفترة.", "No times in this period.")}</EmptyLine>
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
                            <span>{channelAr(item.channel, lang)}</span>
                            <Pill>{ar(item.status, lang)}</Pill>
                            <span className="text-xs text-muted-foreground">{ar(item.scheduling_state, lang)}</span>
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
              <Section title={bm(lang, "معتمد وبانتظار الجدولة", "Approved, awaiting scheduling")}>
                <p className="text-sm text-muted-foreground">
                  <bdi>{(awaiting.approved_specs || []).length}</bdi> {bm(lang, "منشور معتمد", "approved posts")}
{(awaiting.items_total ?? 0) > 0 ? <> {bm(lang, "و", "and")}<bdi>{awaiting.items_total}</bdi> {bm(lang, "عنصر خطة", "plan items")}</> : null}{" "}
{bm(lang, "بانتظار جدولة فعلية.", "awaiting real scheduling.")}{" "}
                  <Link className="underline" to="/brand-marketing/review">{bm(lang, "افتح مراجعة المحتوى", "Open content review")}</Link>
                </p>
              </Section>
            ) : null}

            {(data.publish_records || []).length > 0 ? (
              <Section title={bm(lang, "سجلات النشر", "Publishing records")}>
                <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                  {data.publish_records.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                      <span>{channelAr(r.platform, lang)}</span>
                      <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status, lang)}</Pill>
                      <span className="text-muted-foreground">{fmtDate(r.scheduled_at, lang)}</span>
                      {r.provider_permalink ? (
                        <a className="underline" href={r.provider_permalink} target="_blank" rel="noreferrer">{bm(lang, "رابط المنشور", "Post link")}</a>
                      ) : null}
                    </li>
                  ))}
                </ul>
                {(data.publish_records || []).some((r) => r.status === "ambiguous") ? (
                  <p className="text-sm text-warning" role="alert">
{bm(lang, "يوجد نشر نتيجته غير مؤكدة: لا تُعد النشر، وانتظر التحقق من المنصة أولًا.", "There is publishing with an uncertain outcome: do not republish; wait for platform verification first.")}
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
        title={bm(lang, "خطة الأسبوع", "Week plan")}
        action={
          <button type="button" className={btnPrimary} disabled={busy || !profile}
            title={!profile ? bm(lang, "فعّل التسويق أولًا من النظرة العامة", "Activate marketing first from the overview") : undefined}
            onClick={() => act(() => api("/marketing/workspace/week-plan", { method: "POST" }))}>
{bm(lang, "جهّز خطة الأسبوع", "Prepare the week plan")}
</button>
        }
      >
        {!plan ? (
          <EmptyLine>{bm(lang, "لا توجد خطة أسبوع بعد. جهّزها وهنرتب منتجاتك الجاهزة على أيام الأسبوع للمراجعة.", "No week plan yet. Prepare it and we will arrange your ready products across the week for review.")}</EmptyLine>
        ) : (
          <div className={cardCls}>
            <p className="text-sm text-muted-foreground">
{bm(lang, "أسبوع يبدأ", "Week starting")} {fmtDay(plan.week_start, lang)} {bm(lang, "— الحالة:", "— Status:")} {ar(plan.status, lang)}
            </p>
            {plan.items.length === 0 ? (
              <EmptyLine cta={<Link className={btnGhost} to="/cashier/products/new">{bm(lang, "إضافة منتج جاهز", "Add a ready product")}</Link>}>
{bm(lang, "الخطة فارغة لعدم وجود منتجات جاهزة للتسويق بعد، ولن نوافق على خطة فارغة.", "The plan is empty because there are no marketing-ready products yet, and we will not approve an empty plan.")}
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
                        <img src={p.image_url} alt={p.product_title || bm(lang, "صورة المنتج", "Product image")}
                          className="h-16 w-16 shrink-0 rounded-xl border border-border object-cover" />
                      ) : (
                        <span className="grid h-16 w-16 shrink-0 place-items-center rounded-xl border border-dashed border-border px-1 text-center text-[11px] text-muted-foreground">
{bm(lang, "لا توجد صورة", "No image")}
</span>
                      )}
                      <div className="min-w-0 flex-1 space-y-1">
                        <p className="font-medium text-foreground" dir="auto">
                          {p.headline || p.product_title || bm(lang, "عنصر دون معاينة", "Item without a preview")}
                        </p>
                        {p.caption ? (
                          <p className="whitespace-pre-line text-muted-foreground" dir="auto">{p.caption}</p>
                        ) : null}
                        <p className="flex flex-wrap gap-x-3 text-muted-foreground">
                          {p.product_title && p.headline ? <span dir="auto">{p.product_title}</span> : null}
                          {p.price != null ? <span>{bm(lang, "السعر", "Price")} <bdi>{p.price}</bdi> {p.currency || ""}</span> : null}
                          {p.stock_count != null ? <span>{bm(lang, "المخزون", "Stock")} <bdi>{p.stock_count}</bdi></span> : null}
                          <span>{fmtDate(item.scheduled_at, lang)}</span>
                          <span>{channelAr(item.channel, lang)}</span>
                        </p>
                      </div>
                      <Pill>{ar(item.status, lang)}</Pill>
                    </div>
                    {!item.account_id ? <span className="text-muted-foreground">{bm(lang, "لا يوجد حساب مرتبط", "No connected account")}</span> : null}
                    {item.note ? <span className="text-muted-foreground" dir="auto">{item.note}</span> : null}
                    {plan.status === "in_review" && item.status === "planned" && !hasPreview ? (
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="text-muted-foreground">
{bm(lang, "معاينة العنصر غير متاحة، فلن نوافق عليه من هنا.", "The item preview is not available, so we will not approve it from here.")}
</span>
                        <Link className={btnGhost} to="/brand-marketing/review">
{bm(lang, "افتح مراجعة المحتوى", "Open content review")}
</Link>
                      </span>
                    ) : null}
                    {plan.status === "in_review" && item.status === "planned" && hasPreview ? (
                      <span className="flex gap-1" role="group" aria-label={bm(lang, "قرار العنصر", "Item decision")}>
                        <button type="button"
                          className={itemDecisions[item.id] === "approved" ? btnPrimary : btnGhost}
                          aria-pressed={itemDecisions[item.id] === "approved"}
                          onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "approved" }))}>
{bm(lang, "أوافق على العنصر", "I approve the item")}
</button>
                        <button type="button"
                          className={itemDecisions[item.id] === "rejected" ? btnPrimary : btnGhost}
                          aria-pressed={itemDecisions[item.id] === "rejected"}
                          onClick={() => setItemDecisions((d) => ({ ...d, [item.id]: "rejected" }))}>
{bm(lang, "ارفض العنصر", "Reject the item")}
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
{bm(lang, "إرسال قرارات العناصر", "Send item decisions")}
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
{bm(lang, "نعم، ارفض الخطة كلها", "Yes, reject the whole plan")}
</button>
                    <button type="button" className={btnGhost} onClick={() => setConfirmRejectPlan(false)}>{bm(lang, "لا، عودة", "No, go back")}</button>
                  </>
                ) : (
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => setConfirmRejectPlan(true)}>{bm(lang, "ارفض الخطة", "Reject the plan")}</button>
                )}
              </div>
            ) : null}
            <p className="text-xs text-muted-foreground">
{bm(lang, "موافقة الخطة ليست موافقة نشر: كل منشور يمر على معاينته وموافقتك منفردًا.", "Approving the plan is not approving publishing: every post passes its own preview and your approval separately.")}
</p>
          </div>
        )}
      </Section>
      ) : null}
    </Page>
  );
}
