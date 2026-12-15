import React from "react";
import { Link } from "react-router-dom";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, cardCls,
  channelAr, formatAr, useMarketingData,
} from "../shared";

/**
 * القنوات والأدوات — facebook + instagram explicitly; everything else
 * is named as excluded. Linking/publishing/scheduling capability is
 * reported honestly, never implied by "connected" alone.
 */
export default function ChannelsPage({ enabled }) {
  const channels = useMarketingData("/marketing/workspace/channels-tools", { enabled });
  const data = channels.data;

  return (
    <Page
      title="القنوات والأدوات"
      subtitle="تسويق البراند بيشتغل على فيسبوك وإنستجرام بس."
      actions={<Link className={btnGhost} to="/settings/channels">إعدادات القنوات</Link>}
    >
      <DataState state={channels.state} error={channels.error} onRetry={channels.reload}
        emptyText="لسه مفيش بيانات قنوات.">
        {data ? (
          <>
            <Section title="القنوات">
              {(data.channels || []).length === 0 ? (
                <EmptyLine>لسه مفيش قنوات مسجلة لتسويق البراند.</EmptyLine>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  {(data.channels || []).map((c) => {
                    const supported = (c.supported_formats || [])
                      .map((f) => formatAr(f.media_format))
                      .filter(Boolean);
                    const unsupported = (c.unsupported_formats || [])
                      .map((f) => formatAr(typeof f === "string" ? f : f.media_format))
                      .filter(Boolean);
                    return (
                      <article key={c.platform} className={cardCls}>
                        <p className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-foreground">{channelAr(c.platform)}</span>
                          <Pill tone={c.connected ? "ok" : "muted"}>
                            {c.connected ? "مربوط" : "مش مربوط"}
                          </Pill>
                          <Pill tone={c.can_publish_now ? "ok" : "warn"}>
                            {c.can_publish_now ? "يقدر ينشر دلوقتي" : "النشر مش متاح دلوقتي"}
                          </Pill>
                        </p>
                        {c.display_name ? (
                          <p className="text-sm text-muted-foreground" dir="auto">{c.display_name}</p>
                        ) : null}
                        <p className="text-sm text-muted-foreground">
                          {c.publish_note || (c.can_publish_now
                            ? "النشر بيعدي على موافقتك قبل أي إرسال."
                            : "النشر مش متاح دلوقتي؛ التحضير والمراجعة شغالين.")}
                        </p>
                        <p className="text-sm text-muted-foreground">
                          {supported.length > 0
                            ? <>أشكال مدعومة: {supported.join("، ")}</>
                            : "مفيش أشكال محتوى مدعومة على القناة دي لسه."}
                        </p>
                        {unsupported.length > 0 ? (
                          <p className="text-sm text-muted-foreground">
                            مش مدعوم هنا: {unsupported.join("، ")}.
                          </p>
                        ) : null}
                        {!c.connected ? (
                          <Link className={btnGhost} to={c.link_route || data.link_route || "/settings/channels"}>
                            اربط من إعدادات القنوات
                          </Link>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}
              {(data.excluded_channels || []).length > 0 ? (
                <p className="text-sm text-muted-foreground">
                  مش ضمن تسويق البراند حاليا:{" "}
                  {data.excluded_channels.map((c) => channelAr(c.platform)).join(" و")}.
                </p>
              ) : null}
            </Section>

            <Section title="الأدوات">
              {(data.tools || []).length === 0 ? (
                <EmptyLine>لسه مفيش أدوات مسجلة.</EmptyLine>
              ) : (
                <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                  {(data.tools || []).map((tool) => (
                    <li key={tool.id} className="space-y-1 px-3 py-2.5 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="min-w-0 flex-1 font-medium text-foreground">
                          {tool.label_ar || "أداة تسويق"}
                        </span>
                        <Pill tone={tool.available ? "ok" : "muted"}>
                          {ar(tool.state) === "—"
                            ? (tool.available ? "متاح" : "مش متاح")
                            : ar(tool.state)}
                        </Pill>
                        {/* An unavailable tool gets no open link: the
                            pill and reason say why, a link would
                            promise a screen that cannot do the job. */}
                        {tool.available && tool.route ? (
                          <Link className="shrink-0 underline" to={tool.route}>افتح</Link>
                        ) : null}
                      </div>
                      <p className="leading-6 text-muted-foreground">
                        {tool.reason_ar || (tool.available
                          ? "الأداة دي متاحة من شاشتها."
                          : "الأداة دي مش متاحة دلوقتي.")}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-sm text-muted-foreground">
                المساعد ما يقدرش يربط حسابات ولا ينشر ولا يجدول — دي خطواتك إنت من الشاشة.
              </p>
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
