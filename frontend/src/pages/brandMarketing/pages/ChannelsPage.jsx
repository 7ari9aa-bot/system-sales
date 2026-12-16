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
      subtitle="يعمل تسويق البراند على فيسبوك وإنستجرام فقط."
      actions={<Link className={btnGhost} to="/settings/channels">إعدادات القنوات</Link>}
    >
      <DataState state={channels.state} error={channels.error} onRetry={channels.reload}
        emptyText="لا توجد بيانات قنوات بعد.">
        {data ? (
          <>
            <Section title="القنوات">
              {(data.channels || []).length === 0 ? (
                <EmptyLine>لا توجد قنوات مسجلة لتسويق البراند بعد.</EmptyLine>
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
                            {c.connected ? "مرتبط" : "غير مرتبط"}
                          </Pill>
                          <Pill tone={c.can_publish_now ? "ok" : "warn"}>
                            {c.can_publish_now ? "يمكنه النشر الآن" : "النشر غير متاح الآن"}
                          </Pill>
                        </p>
                        {c.display_name ? (
                          <p className="text-sm text-muted-foreground" dir="auto">{c.display_name}</p>
                        ) : null}
                        <p className="text-sm text-muted-foreground">
                          {c.publish_note || (c.can_publish_now
                            ? "يمر النشر على موافقتك قبل أي إرسال."
                            : "النشر غير متاح الآن؛ التحضير والمراجعة يعملان.")}
                        </p>
                        <p className="text-sm text-muted-foreground">
                          {supported.length > 0
                            ? <>أشكال مدعومة: {supported.join("، ")}</>
                            : "لا توجد أشكال محتوى مدعومة على هذه القناة بعد."}
                        </p>
                        {unsupported.length > 0 ? (
                          <p className="text-sm text-muted-foreground">
                            غير مدعوم هنا: {unsupported.join("، ")}.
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
                  غير مشمول في تسويق البراند حاليًا:{" "}
                  {data.excluded_channels.map((c) => channelAr(c.platform)).join(" و")}.
                </p>
              ) : null}
            </Section>

            <Section title="الأدوات">
              {(data.tools || []).length === 0 ? (
                <EmptyLine>لا توجد أدوات مسجلة بعد.</EmptyLine>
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
                            ? (tool.available ? "متاح" : "غير متاح")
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
                          ? "هذه الأداة متاحة من شاشتها."
                          : "هذه الأداة غير متاحة الآن.")}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-sm text-muted-foreground">
                لا يستطيع المساعد ربط الحسابات أو النشر أو الجدولة — هذه خطواتك أنت من الشاشة.
              </p>
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
