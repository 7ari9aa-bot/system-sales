import React from "react";
import { Link } from "react-router-dom";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, cardCls,
  channelAr, fmtDate, fmtDay, useMarketingData,
} from "../shared";

/**
 * الحملات — read-only grouping over week plans and their content
 * (slice D). No start/pause/schedule/publish controls exist here;
 * decisions stay on review/scheduling/chat cards.
 */
export default function CampaignsPage({ enabled, campaignId }) {
  const [channel, setChannel] = React.useState("");
  const listPath = `/marketing/workspace/campaigns${channel ? `?channel=${channel}` : ""}`;
  const list = useMarketingData(campaignId ? null : listPath, { enabled });
  const detail = useMarketingData(
    campaignId ? `/marketing/workspace/campaigns/${encodeURIComponent(campaignId)}` : null,
    { enabled },
  );

  if (campaignId) {
    const campaign = detail.data?.campaign || {};
    return (
      <Page
        title={campaign.title_ar || (detail.state === "loading" ? "جارٍ تحميل الحملة…" : "حملة")}
        subtitle="للقراءة فقط — القرارات من مراجعة المحتوى والجدولة."
        actions={<Link className={btnGhost} to="/brand-marketing/campaigns">كل الحملات</Link>}
      >
        <DataState state={detail.state} error={detail.error} onRetry={detail.reload}
          emptyText="هذه الحملة غير موجودة أو فارغة.">
          {detail.data ? (
            <>
              <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <Pill>{ar(campaign.status)}</Pill>
                <span>يبدأ {fmtDay(campaign.week_start_local || campaign.week_start)}</span>
                {(campaign.channels || []).map((c) => <span key={c}>{channelAr(c)}</span>)}
                <span><bdi>{campaign.item_count ?? 0}</bdi> عنصر — <bdi>{campaign.content_count ?? 0}</bdi> محتوى</span>
                {(campaign.awaiting_review ?? 0) > 0 ? (
                  <Link className="underline" to="/brand-marketing/review">
                    <bdi>{campaign.awaiting_review}</bdi> بانتظار مراجعتك
                  </Link>
                ) : null}
              </p>
              {campaign.read_only_reason ? (
                <p className="text-sm text-muted-foreground">{campaign.read_only_reason}</p>
              ) : null}
              <Section title="عناصر الحملة">
                {(detail.data.items || []).length === 0 ? (
                  <EmptyLine>لا توجد عناصر في هذه الحملة.</EmptyLine>
                ) : (
                  <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                    {detail.data.items.map((item) => (
                      <li key={item.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                        <span>{fmtDate(item.scheduled_at_local || item.scheduled_at)}</span>
                        <span>{channelAr(item.channel)}</span>
                        <Pill>{ar(item.status)}</Pill>
                        <span className="text-xs text-muted-foreground">{ar(item.scheduling_state)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title="المحتوى">
                {(detail.data.content || []).length === 0 ? (
                  <EmptyLine>لا يوجد محتوى مرتبط بهذه الحملة بعد.</EmptyLine>
                ) : (
                  <ul className="space-y-1 text-sm text-foreground">
                    {detail.data.content.map((row, i) => (
                      <li key={i} className="flex flex-wrap items-center gap-2">
                        <span>منشور — نسخة <bdi>{row.revision}</bdi></span>
                        <Pill>{ar(row.status)}</Pill>
                        <span className="text-muted-foreground">{fmtDate(row.updated_at)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              {(detail.data.publish_records || []).length > 0 ? (
                <Section title="سجلات النشر">
                  <ul className="space-y-1 text-sm">
                    {detail.data.publish_records.map((r) => (
                      <li key={r.id} className="flex flex-wrap items-center gap-2">
                        <span>{channelAr(r.platform)}</span>
                        <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status)}</Pill>
                        <span className="text-muted-foreground">{fmtDate(r.scheduled_at)}</span>
                      </li>
                    ))}
                  </ul>
                </Section>
              ) : null}
            </>
          ) : null}
        </DataState>
      </Page>
    );
  }

  const campaigns = list.data?.campaigns || [];
  const ungrouped = list.data?.ungrouped_content || {};

  return (
    <Page
      title="الحملات"
      subtitle="تجميع للقراءة فقط لخطط الأسبوع ومحتواها — لا تشغيل أو إيقاف من هنا."
      actions={
        <div className="flex gap-1" role="group" aria-label="تصفية القناة">
          {[["", "الكل"], ["facebook", "فيسبوك"], ["instagram", "إنستجرام"]].map(([value, label]) => (
            <button key={value || "all"} type="button" aria-pressed={channel === value}
              disabled={list.state === "loading"}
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
      <DataState
        state={list.state === "ready" && campaigns.length === 0 && !(ungrouped.total > 0) ? "empty" : list.state}
        error={list.error}
        onRetry={list.reload}
        emptyText="لا توجد حملات بعد. ستظهر أول خطة أسبوع هنا كحملة للقراءة."
        emptyCta={<Link className={btnGhost} to="/brand-marketing/scheduling">جهّز خطة أسبوع</Link>}
      >
        <div className="space-y-3">
          {campaigns.map((campaign) => (
            <article key={campaign.id} className={cardCls}>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="min-w-0 flex-1 font-semibold text-foreground" dir="auto">
                  {campaign.title_ar || "حملة أسبوع"}
                </h2>
                <Pill>{ar(campaign.status)}</Pill>
                <Pill>للقراءة فقط</Pill>
              </div>
              <p className="text-sm text-muted-foreground">
                يبدأ {fmtDay(campaign.week_start_local || campaign.week_start)}
                {(campaign.channels || []).length
                  ? <> — {campaign.channels.map(channelAr).join(" و")}</> : null}
                {" "}— <bdi>{campaign.item_count ?? 0}</bdi> عنصر،{" "}
                <bdi>{campaign.content_count ?? 0}</bdi> محتوى
                {(campaign.awaiting_review ?? 0) > 0
                  ? <>، <bdi>{campaign.awaiting_review}</bdi> بانتظار مراجعتك</> : null}
              </p>
              <Link className={btnGhost} to={`/brand-marketing/campaigns/${campaign.id}`}>
                افتح الحملة
              </Link>
            </article>
          ))}
          {ungrouped.total > 0 ? (
            <p className="text-sm text-muted-foreground">
              {ungrouped.note || "محتوى غير مرتبط بأي خطة أسبوع."}{" "}
              (<bdi>{ungrouped.total}</bdi>)
            </p>
          ) : null}
        </div>
      </DataState>
    </Page>
  );
}
