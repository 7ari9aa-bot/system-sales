import React from "react";
import { bm, useBmLang } from "../i18n";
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
const ACTION_EN = {
  approve: "Approve", publish: "Publish", schedule: "Schedule", pause: "Pause",
  cancel: "Cancel", postpone: "Postpone", reject: "Reject", request: "Request",
  view_status: "View status", view_performance: "View performance",
  upgrade_autonomy: "Upgrade autonomy", link_account: "Link an account",
};

/** الرؤى — numbers from marketing records only; absent measurements
 * stay absent, never invented. Channel filter is facebook/instagram. */
export default function InsightsPage({ enabled }) {
  const lang = useBmLang();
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
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page
      title={bm(lang, "الرؤى", "Insights")}
      subtitle={bm(lang, "أرقام من سجلات التسويق الحقيقية — ما لم يُقَس بعد لن نخترعه.", "Numbers from real marketing records — what has not been measured yet, we will not invent.")}
      actions={
        <div className="flex gap-1" role="group" aria-label={bm(lang, "تصفية القناة", "Filter by channel")}>
          {[["", bm(lang, "الكل", "All")], ["facebook", bm(lang, "فيسبوك", "Facebook")], ["instagram", bm(lang, "إنستجرام", "Instagram")]].map(([value, label]) => (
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
        emptyText={bm(lang, "لا توجد بيانات أداء بعد. بمجرد نشر منشور أو تسجيل تجربة ستظهر الأرقام هنا.", "No performance data yet. Once a post is published or an experiment recorded, the numbers appear here.")}>
        {data ? (
          <>
            <Section title={bm(lang, "الأداء", "Performance")}>
              <div className={cardCls}>
                <p className="text-sm text-foreground">
{bm(lang, "نُشر:", "Published:")} <bdi>{data.published_or_verified ?? 0}</bdi> {bm(lang, "— مجدول:", "— Scheduled:")} <bdi>{data.scheduled ?? 0}</bdi> {bm(lang, "— نتيجة غير مؤكدة:", "— Uncertain outcome:")} <bdi>{data.ambiguous ?? 0}</bdi>
                </p>
                <p className="text-sm text-muted-foreground">
                  {Object.entries(data.publish_counts || {})
                    .map(([k, v]) => `${ar(k, lang)}: ${v}`).join(" — ") || bm(lang, "لا توجد سجلات نشر بعد", "No publishing records yet")}
                </p>
                {(data.ambiguous || 0) > 0 ? (
                  <p className="rounded-xl border border-warning/40 bg-warning/10 p-2 text-sm" role="alert">
{bm(lang, "يوجد نشر نتيجته غير مؤكدة: لا تُعد النشر، وانتظر التحقق من المنصة أولًا.", "There is publishing with an uncertain outcome: do not republish; wait for platform verification first.")}
</p>
                ) : null}
                {data.scope_note ? <p className="text-xs text-muted-foreground">{data.scope_note}</p> : null}
              </div>
            </Section>

            <Section title={bm(lang, "أحدث النشر", "Latest publishing")}>
              {(data.recent_publishes || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا يوجد نشر بعد مجدول أو منشور.", "Nothing scheduled or published yet.")}</EmptyLine>
              ) : (
                <ul className="space-y-2">
                  {data.recent_publishes.map((r) => (
                    <li key={r.id} className={cardCls}>
                      <p className="flex flex-wrap items-center gap-2 text-sm">
                        <span>{channelAr(r.platform, lang)}</span>
                        <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status, lang)}</Pill>
                        <span className="text-muted-foreground">{bm(lang, "موعد", "Time")} {fmtDate(r.scheduled_at, lang)}</span>
                        {r.provider_permalink ? (
                          <a className="underline" href={r.provider_permalink} target="_blank" rel="noreferrer">{bm(lang, "رابط المنشور", "Post link")}</a>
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

            <Section title={bm(lang, "تكلفة المنشور المقبول", "Cost per accepted post")}>
              {cost.cost_per_accepted_post_usd ? (
                <p className="text-sm text-foreground">
                  <bdi>{cost.cost_per_accepted_post_usd}</bdi> {bm(lang, "دولار للمنشور المقبول (إجمالي", "USD per accepted post (total")} <bdi>{cost.total_cost_usd}</bdi> {bm(lang, "على", "over")} <bdi>{cost.accepted_posts}</bdi> {bm(lang, "منشور مقبول", "accepted posts")}
{cost.unpriced_calls ? <>{bm(lang, "، وفيه", ", including")} <bdi>{cost.unpriced_calls}</bdi> {bm(lang, "نداء سعره غير معروف وغير محسوب", "calls with unknown price, not counted")}</> : null})
                </p>
              ) : (
                <EmptyLine>{cost.note || bm(lang, "لا توجد بيانات تكلفة كافية بعد.", "Not enough cost data yet.")}</EmptyLine>
              )}
            </Section>

            <Section title={bm(lang, "التجارب", "Experiments")}>
              <div className={cardCls}>
                {(data.experiments || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد تجارب مسجلة بعد.", "No experiments recorded yet.")}</EmptyLine>
                ) : (
                  <ul className="space-y-2">
                    {data.experiments.map((e) => (
                      <li key={e.id} className="space-y-1 rounded-xl border border-border p-3 text-sm">
                        <p className="flex flex-wrap items-center gap-2">
                          <span dir="auto" className="font-medium">{e.name}</span>
                          <Pill>{ar(e.status, lang)}</Pill>
                          <span className="text-muted-foreground">{bm(lang, "يقيس:", "Measures:")} <span dir="auto">{e.metric}</span></span>
                        </p>
                        <p className="text-muted-foreground" dir="auto">{e.hypothesis}</p>
                        {e.result?.summary ? <p dir="auto">{bm(lang, "النتيجة:", "Result:")} {e.result.summary}</p> : null}
                        {e.status === "planned" ? (
                          <button type="button" className={btnGhost} disabled={busy}
                            onClick={() => act(() => api(
                              `/marketing/workspace/insights/experiments/${e.id}`,
                              { method: "POST", body: { status: "running" } }))}>
{bm(lang, "ابدأ التجربة", "Start the experiment")}
</button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
                <label className="block text-sm">{bm(lang, "اسم التجربة", "Experiment name")}
<input className={inputCls} dir="auto" value={exp.name}
                    onChange={(e) => setExp({ ...exp, name: e.target.value })} />
                </label>
                <label className="block text-sm">{bm(lang, "الفرضية", "Hypothesis")}
<input className={inputCls} dir="auto" value={exp.hypothesis}
                    onChange={(e) => setExp({ ...exp, hypothesis: e.target.value })} />
                </label>
                <label className="block text-sm">{bm(lang, "المقياس", "Metric")}
<input className={inputCls} dir="auto" value={exp.metric}
                    onChange={(e) => setExp({ ...exp, metric: e.target.value })} />
                </label>
                <button type="button" className={btnGhost}
                  disabled={busy || !exp.name || !exp.hypothesis || !exp.metric}
                  onClick={() => act(() => api("/marketing/workspace/insights/experiments",
                    { method: "POST", body: exp }))}>
{bm(lang, "سجّل تجربة", "Record an experiment")}
</button>
              </div>
            </Section>

            <Section title={bm(lang, "سجل الثقة", "Trust log")}>
              <p className="text-sm text-foreground">
{bm(lang, "محاولات مرفوضة:", "Refused attempts:")} <bdi>{data.refused_actions ?? bm(lang, "غير معروف", "Unknown")}</bdi>
              </p>
              {(data.trust_ledger || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد أفعال مسجلة بعد.", "No actions recorded yet.")}</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {data.trust_ledger.map((t, i) => (
                    <li key={i}>
                      {t.actor_kind === "merchant" ? bm(lang, "أنت", "You") : t.actor_kind === "assistant" ? bm(lang, "المساعد", "Assistant") : bm(lang, "النظام", "System")}
                      {" — "}{(lang === "en" ? ACTION_EN : ACTION_AR)[t.action] || bm(lang, "إجراء مسجل", "Recorded action")}
                      {" — "}{t.allowed ? bm(lang, "نُفّذ/سُجّل", "Done/recorded") : bm(lang, "رُفض", "Rejected")}
                      {" "}<span className="text-muted-foreground">({fmtDate(t.created_at, lang)})</span>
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
