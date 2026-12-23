import React from "react";
import { bm, useBmLang } from "../i18n";
import { Link } from "react-router-dom";
import {
  DataState, Page, ar, btnGhost, cardCls, channelAr, useMarketingData,
} from "../shared";

/** الاستوديو — rendered outputs only. The real product image stays
 * locked; only the backdrop may be generated. Price/stock resolve from
 * the catalog at preparation, approval, and publish. */
export default function StudioPage({ workspace, enabled }) {
  const lang = useBmLang();
  const lib = useMarketingData("/marketing/workspace/library?kind=rendered", { enabled });
  const rendered = (lib.data?.assets || lib.data?.items || [])
    .filter((a) => a.kind === "rendered");

  return (
    <Page
      title={bm(lang, "الاستوديو", "Studio")}
      subtitle={bm(lang, "صورة المنتج الحقيقية مثبّتة كما هي، والخلفية فقط هي التي يمكن توليدها.", "The real product image stays fixed as it is; only the backdrop can be generated.")}
      actions={<Link className={btnGhost} to="/brand-marketing/review">{bm(lang, "مراجعة المحتوى", "Content review")}</Link>}
    >
      <p className="text-sm text-muted-foreground">
{bm(lang, "يأتي السعر والتوفر من الكتالوج وقت التجهيز والموافقة والنشر، فإن تغيّرا يعود المنشور إلى مراجعتك. منشورات بانتظار مراجعتك:", "Price and availability come from the catalog at preparation, approval and publishing time; if they change, the post returns to your review. Posts awaiting your review:")} <bdi>{workspace?.queue_count ?? 0}</bdi>
      </p>
      <DataState
        state={lib.state === "ready" && rendered.length === 0 ? "empty" : lib.state}
        error={lib.error}
        onRetry={lib.reload}
        emptyText={bm(lang, "لا توجد صور مُصيَّرة من الاستوديو بعد. بمجرد تجهيز منشور ستظهر صوره هنا.", "No rendered studio images yet. Once a post is prepared, its images appear here.")}
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">{bm(lang, "طلب منشور من المحادثة", "Request a post from the chat")}</Link>}
      >
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rendered.map((a) => (
            <article key={a.id} className={cardCls}>
              {a.storage_ref && /^https?:/.test(a.storage_ref) ? (
                <img src={a.storage_ref} alt={a.title || bm(lang, "صورة مصيّرة", "Rendered image")}
                  className="h-32 w-full rounded-xl border border-border object-cover" />
              ) : (
                <p className="grid h-32 place-items-center rounded-xl border border-dashed border-border text-sm text-muted-foreground">
{bm(lang, "الصورة دون مرجع تخزين بعد", "The image has no storage reference yet")}
</p>
              )}
              <p className="text-sm text-foreground" dir="auto">{a.title || bm(lang, "صورة مصيّرة", "Rendered image")}</p>
              <p className="text-xs text-muted-foreground">
                {a.channel ? `${channelAr(a.channel, lang)} — ` : ""}
                {a.width ? <><bdi>{a.width}×{a.height}</bdi> — </> : null}
{bm(lang, "فحص:", "Check:")} {ar(a.check_status, lang)}
              </p>
            </article>
          ))}
        </div>
      </DataState>
    </Page>
  );
}
