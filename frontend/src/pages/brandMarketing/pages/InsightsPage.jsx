import React from "react";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, cardCls,
  channelAr, errorAr, fmtDate, inputCls, useMarketingData,
} from "../shared";

const ACTION_AR = {
  approve: "موافقة", publish: "نشر", schedule: "جدولة", pause: "إيقاف",
  cancel: "إلغاء", postpone: "تأجيل", reject: "رفض", request: "طلب",
  view_status: "عرض الحالة", view_performance: "عرض الأداء",
  upgrade_autonomy: "ترقية استقلالية", link_account: "ربط حساب",
};

/** الرؤى — numbers from marketing records only; absent measurements
 * stay absent, never invented. Channel filter is facebook/instagram. */
export default function InsightsPage({ enabled }) {
  const [channel, setChannel] = React.useState("");
  const insights = useMarketingData(
    `/marketing/workspace/insights${channel ? `?channel=${channel}` : ""}`,
    { enabled },
  );
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [exp, setExp] = React.useState({ name: "", hypothesis: "", metric: "" });
  const data = insights.data;
  const cost = data?.cost || {};

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await insights.reload();
    } catch (e) {
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page
      title="الرؤى"
      subtitle="أرقام من سجلات التسويق الحقيقية — ما لم يُقَس بعد لن نخترعه."
      actions={
        <div className="flex gap-1" role="group" aria-label="تصفية القناة">
          {[["", "الكل"], ["facebook", "فيسبوك"], ["instagram", "إنستجرام"]].map(([value, label]) => (
            <button key={value || "all"} type="button" aria-pressed={channel === value}
              disabled={insights.state === "loading"}
              onClick={() => setChannel(value)}
              className={channel === value
                ? "inline-flex min-h-11 items-center rounded-xl bg-foreground px-4 py-2 text-sm font-medium text-background"
                : btnGhost}>
              {label}
            </button>
          ))}
        </div>
      }
    >
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      {/* Backend "empty" means no measurements yet, not "hide the
          page": the sections carry their own honest empty lines and
          the experiment form must stay reachable to create data. */}
      <DataState
        state={insights.state === "empty" && data ? "ready" : insights.state}
        error={insights.error} onRetry={insights.reload}
        emptyText="لا توجد بيانات أداء بعد. بمجرد نشر منشور أو تسجيل تجربة ستظهر الأرقام هنا.">
        {data ? (
          <>
            <Section title="الأداء">
              <div className={cardCls}>
                <p className="text-sm text-foreground">
                  نُشر: <bdi>{data.published_or_verified ?? 0}</bdi> —
                  مجدول: <bdi>{data.scheduled ?? 0}</bdi> —
                  نتيجة غير مؤكدة: <bdi>{data.ambiguous ?? 0}</bdi>
                </p>
                <p className="text-sm text-muted-foreground">
                  {Object.entries(data.publish_counts || {})
                    .map(([k, v]) => `${ar(k)}: ${v}`).join(" — ") || "لا توجد سجلات نشر بعد"}
                </p>
                {(data.ambiguous || 0) > 0 ? (
                  <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-2 text-sm" role="alert">
                    يوجد نشر نتيجته غير مؤكدة: لا تُعد النشر، وانتظر التحقق من المنصة أولًا.
                  </p>
                ) : null}
                {data.scope_note ? <p className="text-xs text-muted-foreground">{data.scope_note}</p> : null}
              </div>
            </Section>

            <Section title="أحدث النشر">
              {(data.recent_publishes || []).length === 0 ? (
                <EmptyLine>لا يوجد نشر بعد مجدول أو منشور.</EmptyLine>
              ) : (
                <ul className="space-y-2">
                  {data.recent_publishes.map((r) => (
                    <li key={r.id} className={cardCls}>
                      <p className="flex flex-wrap items-center gap-2 text-sm">
                        <span>{channelAr(r.platform)}</span>
                        <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status)}</Pill>
                        <span className="text-muted-foreground">موعد {fmtDate(r.scheduled_at)}</span>
                        {r.provider_permalink ? (
                          <a className="underline" href={r.provider_permalink} target="_blank" rel="noreferrer">رابط المنشور</a>
                        ) : null}
                      </p>
                      {r.caption ? (
                        <p className="whitespace-pre-line text-sm text-muted-foreground" dir="auto">{r.caption}</p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            <Section title="تكلفة المنشور المقبول">
              {cost.cost_per_accepted_post_usd ? (
                <p className="text-sm text-foreground">
                  <bdi>{cost.cost_per_accepted_post_usd}</bdi> دولار للمنشور المقبول
                  (إجمالي <bdi>{cost.total_cost_usd}</bdi> على <bdi>{cost.accepted_posts}</bdi> منشور مقبول
                  {cost.unpriced_calls ? <>، وفيه <bdi>{cost.unpriced_calls}</bdi> نداء سعره غير معروف وغير محسوب</> : null})
                </p>
              ) : (
                <EmptyLine>{cost.note || "لا توجد بيانات تكلفة كافية بعد."}</EmptyLine>
              )}
            </Section>

            <Section title="التجارب">
              <div className={cardCls}>
                {(data.experiments || []).length === 0 ? (
                  <EmptyLine>لا توجد تجارب مسجلة بعد.</EmptyLine>
                ) : (
                  <ul className="space-y-2">
                    {data.experiments.map((e) => (
                      <li key={e.id} className="space-y-1 rounded-xl border border-border p-3 text-sm">
                        <p className="flex flex-wrap items-center gap-2">
                          <span dir="auto" className="font-medium">{e.name}</span>
                          <Pill>{ar(e.status)}</Pill>
                          <span className="text-muted-foreground">يقيس: <span dir="auto">{e.metric}</span></span>
                        </p>
                        <p className="text-muted-foreground" dir="auto">{e.hypothesis}</p>
                        {e.result?.summary ? <p dir="auto">النتيجة: {e.result.summary}</p> : null}
                        {e.status === "planned" ? (
                          <button type="button" className={btnGhost} disabled={busy}
                            onClick={() => act(() => api(
                              `/marketing/workspace/insights/experiments/${e.id}`,
                              { method: "POST", body: { status: "running" } }))}>
                            ابدأ التجربة
                          </button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
                <label className="block text-sm">اسم التجربة
                  <input className={inputCls} dir="auto" value={exp.name}
                    onChange={(e) => setExp({ ...exp, name: e.target.value })} />
                </label>
                <label className="block text-sm">الفرضية
                  <input className={inputCls} dir="auto" value={exp.hypothesis}
                    onChange={(e) => setExp({ ...exp, hypothesis: e.target.value })} />
                </label>
                <label className="block text-sm">المقياس
                  <input className={inputCls} dir="auto" value={exp.metric}
                    onChange={(e) => setExp({ ...exp, metric: e.target.value })} />
                </label>
                <button type="button" className={btnGhost}
                  disabled={busy || !exp.name || !exp.hypothesis || !exp.metric}
                  onClick={() => act(() => api("/marketing/workspace/insights/experiments",
                    { method: "POST", body: exp }))}>
                  سجّل تجربة
                </button>
              </div>
            </Section>

            <Section title="سجل الثقة">
              <p className="text-sm text-foreground">
                محاولات مرفوضة: <bdi>{data.refused_actions ?? "غير معروف"}</bdi>
              </p>
              {(data.trust_ledger || []).length === 0 ? (
                <EmptyLine>لا توجد أفعال مسجلة بعد.</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {data.trust_ledger.map((t, i) => (
                    <li key={i}>
                      {t.actor_kind === "merchant" ? "أنت" : t.actor_kind === "assistant" ? "المساعد" : "النظام"}
                      {" — "}{ACTION_AR[t.action] || "إجراء مسجل"}
                      {" — "}{t.allowed ? "نُفّذ/سُجّل" : "رُفض"}
                      {" "}<span className="text-muted-foreground">({fmtDate(t.created_at)})</span>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
