import React from "react";
import { bm, useBmLang } from "../i18n";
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
  const lang = useBmLang();
  const channels = useMarketingData("/marketing/workspace/channels-tools", { enabled });
  const data = channels.data;

  return (
    <Page
      title={bm(lang, "القنوات والأدوات", "Channels and tools")}
      subtitle={bm(lang, "يعمل تسويق البراند على فيسبوك وإنستجرام فقط.", "Brand marketing works on Facebook and Instagram only.")}
      actions={<Link className={btnGhost} to="/settings/channels">{bm(lang, "إعدادات القنوات", "Channel settings")}</Link>}
    >
      <DataState state={channels.state} error={channels.error} onRetry={channels.reload}
        emptyText={bm(lang, "لا توجد بيانات قنوات بعد.", "No channel data yet.")}>
        {data ? (
          <>
            <Section title={bm(lang, "القنوات", "Channels")}>
              {(data.channels || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد قنوات مسجلة لتسويق البراند بعد.", "No channels registered for brand marketing yet.")}</EmptyLine>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  {(data.channels || []).map((c) => {
                    const supported = (c.supported_formats || [])
                      .map((f) => formatAr(f.media_format, lang))
                      .filter(Boolean);
                    const unsupported = (c.unsupported_formats || [])
                      .map((f) => formatAr(typeof f === "string" ? f : f.media_format, lang))
                      .filter(Boolean);
                    return (
                      <article key={c.platform} className={cardCls}>
                        <p className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-foreground">{channelAr(c.platform, lang)}</span>
                          <Pill tone={c.connected ? "ok" : "muted"}>
                            {c.connected ? bm(lang, "مرتبط", "Connected") : bm(lang, "غير مرتبط", "Not connected")}
                          </Pill>
                          <Pill tone={c.can_publish_now ? "ok" : "warn"}>
                            {c.can_publish_now ? bm(lang, "يمكنه النشر الآن", "Can publish now") : bm(lang, "النشر غير متاح الآن", "Publishing is not available now")}
                          </Pill>
                        </p>
                        {c.display_name ? (
                          <p className="text-sm text-muted-foreground" dir="auto">{c.display_name}</p>
                        ) : null}
                        <p className="text-sm text-muted-foreground">
                          {c.publish_note || (c.can_publish_now
                            ? bm(lang, "يمر النشر على موافقتك قبل أي إرسال.", "Publishing passes your approval before anything is sent.")
                            : bm(lang, "النشر غير متاح الآن؛ التحضير والمراجعة يعملان.", "Publishing is not available now; preparation and review work."))}
                        </p>
                        <p className="text-sm text-muted-foreground">
                          {supported.length > 0
                            ? <>{bm(lang, "أشكال مدعومة:", "Supported formats:")} {supported.join(bm(lang, "، ", ", "))}</>
                            : bm(lang, "لا توجد أشكال محتوى مدعومة على هذه القناة بعد.", "No content formats are supported on this channel yet.")}
                        </p>
                        {unsupported.length > 0 ? (
                          <p className="text-sm text-muted-foreground">
{bm(lang, "غير مدعوم هنا:", "Not supported here:")} {unsupported.join(bm(lang, "، ", ", "))}.
                          </p>
                        ) : null}
                        {!c.connected ? (
                          <Link className={btnGhost} to={c.link_route || data.link_route || "/settings/channels"}>
{bm(lang, "اربط من إعدادات القنوات", "Link from channel settings")}
</Link>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}
              {(data.excluded_channels || []).length > 0 ? (
                <p className="text-sm text-muted-foreground">
{bm(lang, "غير مشمول في تسويق البراند حاليًا:", "Not currently included in brand marketing:")}{" "}
                  {data.excluded_channels.map((c) => channelAr(c.platform, lang)).join(bm(lang, " و", " and "))}.
                </p>
              ) : null}
            </Section>

            <Section title={bm(lang, "الأدوات", "Tools")}>
              {(data.tools || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد أدوات مسجلة بعد.", "No tools registered yet.")}</EmptyLine>
              ) : (
                <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
                  {(data.tools || []).map((tool) => (
                    <li key={tool.id} className="space-y-1 px-3 py-2.5 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="min-w-0 flex-1 font-medium text-foreground">
                          {tool.label_ar || bm(lang, "أداة تسويق", "Marketing tool")}
                        </span>
                        <Pill tone={tool.available ? "ok" : "muted"}>
                          {ar(tool.state, lang) === "—"
                            ? (tool.available ? bm(lang, "متاح", "Available") : bm(lang, "غير متاح", "Not available"))
                            : ar(tool.state, lang)}
                        </Pill>
                        {/* An unavailable tool gets no open link: the
                            pill and reason say why, a link would
                            promise a screen that cannot do the job. */}
                        {tool.available && tool.route ? (
                          <Link className="shrink-0 underline" to={tool.route}>{bm(lang, "افتح", "Open")}</Link>
                        ) : null}
                      </div>
                      <p className="leading-6 text-muted-foreground">
                        {tool.reason_ar || (tool.available
                          ? bm(lang, "هذه الأداة متاحة من شاشتها.", "This tool is available from its own screen.")
                          : bm(lang, "هذه الأداة غير متاحة الآن.", "This tool is not available now."))}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-sm text-muted-foreground">
{bm(lang, "لا يستطيع المساعد ربط الحسابات أو النشر أو الجدولة — هذه خطواتك أنت من الشاشة.", "The assistant cannot link accounts, publish or schedule — those are your steps from the screen.")}
</p>
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
