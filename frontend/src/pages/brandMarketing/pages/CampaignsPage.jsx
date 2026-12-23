import React from "react";
import { bm, useBmLang } from "../i18n";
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
  const lang = useBmLang();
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
        title={campaign.title_ar || (detail.state === "loading" ? bm(lang, "جارٍ تحميل الحملة…", "Loading the campaign…") : bm(lang, "حملة", "Campaign"))}
        subtitle={bm(lang, "للقراءة فقط — القرارات من مراجعة المحتوى والجدولة.", "Read-only — decisions happen in content review and scheduling.")}
        actions={<Link className={btnGhost} to="/brand-marketing/campaigns">{bm(lang, "كل الحملات", "All campaigns")}</Link>}
      >
        <DataState state={detail.state} error={detail.error} onRetry={detail.reload}
          emptyText={bm(lang, "هذه الحملة غير موجودة أو فارغة.", "This campaign does not exist or is empty.")}>
          {detail.data ? (
            <>
              <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <Pill>{ar(campaign.status, lang)}</Pill>
                <span>{bm(lang, "يبدأ", "Starts")} {fmtDay(campaign.week_start_local || campaign.week_start, lang)}</span>
                {(campaign.channels || []).map((c) => <span key={c}>{channelAr(c, lang)}</span>)}
                <span><bdi>{campaign.item_count ?? 0}</bdi> {bm(lang, "عنصر —", "items —")} <bdi>{campaign.content_count ?? 0}</bdi> {bm(lang, "محتوى", "content items")}</span>
                {(campaign.awaiting_review ?? 0) > 0 ? (
                  <Link className="underline" to="/brand-marketing/review">
                    <bdi>{campaign.awaiting_review}</bdi> {bm(lang, "بانتظار مراجعتك", "awaiting your review")}
</Link>
                ) : null}
              </p>
              {campaign.read_only_reason ? (
                <p className="text-sm text-muted-foreground">{campaign.read_only_reason}</p>
              ) : null}
              <Section title={bm(lang, "عناصر الحملة", "Campaign items")}>
                {(detail.data.items || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد عناصر في هذه الحملة.", "No items in this campaign.")}</EmptyLine>
                ) : (
                  <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                    {detail.data.items.map((item) => (
                      <li key={item.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                        <span>{fmtDate(item.scheduled_at_local || item.scheduled_at, lang)}</span>
                        <span>{channelAr(item.channel, lang)}</span>
                        <Pill>{ar(item.status, lang)}</Pill>
                        <span className="text-xs text-muted-foreground">{ar(item.scheduling_state, lang)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title={bm(lang, "المحتوى", "Content")}>
                {(detail.data.content || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا يوجد محتوى مرتبط بهذه الحملة بعد.", "No content linked to this campaign yet.")}</EmptyLine>
                ) : (
                  <ul className="space-y-1 text-sm text-foreground">
                    {detail.data.content.map((row, i) => (
                      <li key={i} className="flex flex-wrap items-center gap-2">
                        <span>{bm(lang, "منشور — نسخة", "Post — version")} <bdi>{row.revision}</bdi></span>
                        <Pill>{ar(row.status, lang)}</Pill>
                        <span className="text-muted-foreground">{fmtDate(row.updated_at, lang)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              {(detail.data.publish_records || []).length > 0 ? (
                <Section title={bm(lang, "سجلات النشر", "Publishing records")}>
                  <ul className="space-y-1 text-sm">
                    {detail.data.publish_records.map((r) => (
                      <li key={r.id} className="flex flex-wrap items-center gap-2">
                        <span>{channelAr(r.platform, lang)}</span>
                        <Pill tone={r.status === "ambiguous" ? "warn" : "muted"}>{ar(r.status, lang)}</Pill>
                        <span className="text-muted-foreground">{fmtDate(r.scheduled_at, lang)}</span>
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
      title={bm(lang, "الحملات", "Campaigns")}
      subtitle={bm(lang, "تجميع للقراءة فقط لخطط الأسبوع ومحتواها — لا تشغيل أو إيقاف من هنا.", "A read-only grouping of week plans and their content — nothing is run or paused from here.")}
      actions={
        <div className="flex gap-1" role="group" aria-label={bm(lang, "تصفية القناة", "Filter by channel")}>
          {[["", bm(lang, "الكل", "All")], ["facebook", bm(lang, "فيسبوك", "Facebook")], ["instagram", bm(lang, "إنستجرام", "Instagram")]].map(([value, label]) => (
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
        emptyText={bm(lang, "لا توجد حملات بعد. ستظهر أول خطة أسبوع هنا كحملة للقراءة.", "No campaigns yet. The first week plan will appear here as a read-only campaign.")}
        emptyCta={<Link className={btnGhost} to="/brand-marketing/scheduling">{bm(lang, "جهّز خطة أسبوع", "Prepare a week plan")}</Link>}
      >
        <div className="space-y-3">
          {campaigns.map((campaign) => (
            <article key={campaign.id} className={cardCls}>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="min-w-0 flex-1 font-semibold text-foreground" dir="auto">
                  {campaign.title_ar || bm(lang, "حملة أسبوع", "Week campaign")}
                </h2>
                <Pill>{ar(campaign.status, lang)}</Pill>
                <Pill>{bm(lang, "للقراءة فقط", "Read-only")}</Pill>
              </div>
              <p className="text-sm text-muted-foreground">
{bm(lang, "يبدأ", "Starts")} {fmtDay(campaign.week_start_local || campaign.week_start, lang)}
                {(campaign.channels || []).length
                  ? <> — {campaign.channels.map((v) => channelAr(v, lang)).join(bm(lang, " و", " and "))}</> : null}
                {" "}— <bdi>{campaign.item_count ?? 0}</bdi> {bm(lang, "عنصر،", "items,")}{" "}
                <bdi>{campaign.content_count ?? 0}</bdi> {bm(lang, "محتوى", "content items")}
{(campaign.awaiting_review ?? 0) > 0
                  ? <>{bm(lang, "،", ",")} <bdi>{campaign.awaiting_review}</bdi> {bm(lang, "بانتظار مراجعتك", "awaiting your review")}</> : null}
              </p>
              <Link className={btnGhost} to={`/brand-marketing/campaigns/${campaign.id}`}>
{bm(lang, "افتح الحملة", "Open the campaign")}
</Link>
            </article>
          ))}
          {ungrouped.total > 0 ? (
            <p className="text-sm text-muted-foreground">
              {ungrouped.note || bm(lang, "محتوى غير مرتبط بأي خطة أسبوع.", "Content not linked to any week plan.")}{" "}
              (<bdi>{ungrouped.total}</bdi>)
            </p>
          ) : null}
        </div>
      </DataState>
    </Page>
  );
}
