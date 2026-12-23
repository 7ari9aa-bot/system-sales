import React from "react";
import { bm, useBmLang } from "../i18n";
import { Link } from "react-router-dom";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, cardCls,
  channelAr, useMarketingData,
} from "../shared";

/** الحسابات — connected facebook/instagram accounts for this workspace.
 * Linking itself lives in global channel settings, never here. */
export default function AccountsPage({ enabled }) {
  const lang = useBmLang();
  const accounts = useMarketingData("/marketing/workspace/accounts", { enabled });
  const data = accounts.data;

  return (
    <Page
      title={bm(lang, "الحسابات", "Accounts")}
      subtitle={bm(lang, "حسابات فيسبوك وإنستجرام التي يعمل عليها التسويق.", "The Facebook and Instagram accounts marketing works on.")}
      actions={<Link className={btnGhost} to="/brand-marketing/settings">{bm(lang, "إعدادات التسويق", "Marketing settings")}</Link>}
    >
      <DataState state={accounts.state} error={accounts.error} onRetry={accounts.reload}
        emptyText={bm(lang, "لا توجد بيانات حسابات بعد.", "No account data yet.")}>
        {data ? (
          <>
            <p className="text-sm text-muted-foreground">
              {data.store_name ? <><span dir="auto">{data.store_name}</span> — </> : null}
{bm(lang, "حالة التسويق:", "Marketing status:")} {data.profile_status ? ar(data.profile_status, lang) : bm(lang, "غير مفعّل", "Not activated")}
            </p>
            <Section title={bm(lang, "الحسابات المرتبطة", "Connected accounts")}>
              {(data.channels || []).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد حسابات قنوات مسجلة بعد.", "No channel accounts registered yet.")}</EmptyLine>
              ) : (
                <div className="space-y-2">
                  {(data.channels || []).map((c) => (
                    <div key={c.platform} className={cardCls}>
                      <p className="flex flex-wrap items-center gap-2 text-sm">
                        <span className="font-medium text-foreground">{channelAr(c.platform, lang)}</span>
                        <Pill tone={c.connected ? "ok" : "muted"}>
                          {c.connected ? bm(lang, "مرتبط", "Connected") : bm(lang, "غير مرتبط", "Not connected")}
                        </Pill>
                        {c.display_name ? <span dir="auto" className="text-muted-foreground">{c.display_name}</span> : null}
                      </p>
                      <p className="text-sm text-muted-foreground">
                        {c.publish_note || (c.can_publish_now
                          ? bm(lang, "يمر النشر على موافقتك قبل أي إرسال.", "Publishing passes your approval before anything is sent.")
                          : bm(lang, "النشر غير متاح الآن؛ التحضير والمراجعة يعملان.", "Publishing is not available now; preparation and review work."))}
                      </p>
                      {!c.connected ? (
                        <Link className={btnGhost} to="/settings/channels">{bm(lang, "اربط من إعدادات القنوات", "Link from channel settings")}</Link>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </Section>
            <p className="text-sm text-muted-foreground">
{bm(lang, "صلاحيات المساعد ومستوى الاستقلالية في", "Assistant permissions and autonomy level are in")}{" "}
              <Link className="underline" to="/brand-marketing/settings">{bm(lang, "إعدادات التسويق", "Marketing settings")}</Link>.
            </p>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
