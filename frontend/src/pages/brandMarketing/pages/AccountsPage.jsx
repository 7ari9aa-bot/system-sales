import React from "react";
import { Link } from "react-router-dom";
import {
  DataState, EmptyLine, Page, Pill, Section, ar, btnGhost, cardCls,
  channelAr, useMarketingData,
} from "../shared";

/** الحسابات — connected facebook/instagram accounts for this workspace.
 * Linking itself lives in global channel settings, never here. */
export default function AccountsPage({ enabled }) {
  const accounts = useMarketingData("/marketing/workspace/accounts", { enabled });
  const data = accounts.data;

  return (
    <Page
      title="الحسابات"
      subtitle="حسابات فيسبوك وإنستجرام التي يعمل عليها التسويق."
      actions={<Link className={btnGhost} to="/brand-marketing/settings">إعدادات التسويق</Link>}
    >
      <DataState state={accounts.state} error={accounts.error} onRetry={accounts.reload}
        emptyText="لا توجد بيانات حسابات بعد.">
        {data ? (
          <>
            <p className="text-sm text-muted-foreground">
              {data.store_name ? <><span dir="auto">{data.store_name}</span> — </> : null}
              حالة التسويق: {data.profile_status ? ar(data.profile_status) : "غير مفعّل"}
            </p>
            <Section title="الحسابات المرتبطة">
              {(data.channels || []).length === 0 ? (
                <EmptyLine>لا توجد حسابات قنوات مسجلة بعد.</EmptyLine>
              ) : (
                <div className="space-y-2">
                  {(data.channels || []).map((c) => (
                    <div key={c.platform} className={cardCls}>
                      <p className="flex flex-wrap items-center gap-2 text-sm">
                        <span className="font-medium text-foreground">{channelAr(c.platform)}</span>
                        <Pill tone={c.connected ? "ok" : "muted"}>
                          {c.connected ? "مرتبط" : "غير مرتبط"}
                        </Pill>
                        {c.display_name ? <span dir="auto" className="text-muted-foreground">{c.display_name}</span> : null}
                      </p>
                      <p className="text-sm text-muted-foreground">
                        {c.publish_note || (c.can_publish_now
                          ? "يمر النشر على موافقتك قبل أي إرسال."
                          : "النشر غير متاح الآن؛ التحضير والمراجعة يعملان.")}
                      </p>
                      {!c.connected ? (
                        <Link className={btnGhost} to="/settings/channels">اربط من إعدادات القنوات</Link>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </Section>
            <p className="text-sm text-muted-foreground">
              صلاحيات المساعد ومستوى الاستقلالية في{" "}
              <Link className="underline" to="/brand-marketing/settings">إعدادات التسويق</Link>.
            </p>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
