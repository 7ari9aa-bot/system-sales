import React from "react";
import { Link } from "react-router-dom";
import {
  DataState, Page, ar, btnGhost, cardCls, channelAr, useMarketingData,
} from "../shared";

/** الاستوديو — rendered outputs only. The real product image stays
 * locked; only the backdrop may be generated. Price/stock resolve from
 * the catalog at preparation, approval, and publish. */
export default function StudioPage({ workspace, enabled }) {
  const lib = useMarketingData("/marketing/workspace/library?kind=rendered", { enabled });
  const rendered = (lib.data?.assets || lib.data?.items || [])
    .filter((a) => a.kind === "rendered");

  return (
    <Page
      title="الاستوديو"
      subtitle="صورة المنتج الحقيقية مقفولة زي ما هي، والخلفية بس هي اللي ممكن تتولد."
      actions={<Link className={btnGhost} to="/brand-marketing/review">مراجعة المحتوى</Link>}
    >
      <p className="text-sm text-muted-foreground">
        السعر والتوفر بييجوا من الكتالوج وقت التجهيز والموافقة والنشر، فلو اتغيروا
        البوست بيرجع لمراجعتك. بوستات مستنية مراجعتك: <bdi>{workspace?.queue_count ?? 0}</bdi>
      </p>
      <DataState
        state={lib.state === "ready" && rendered.length === 0 ? "empty" : lib.state}
        error={lib.error}
        onRetry={lib.reload}
        emptyText="لسه مفيش صور مصيّرة من الاستوديو. أول ما يتجهز بوست هتظهر صوره هنا."
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">اطلب بوست من الشات</Link>}
      >
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rendered.map((a) => (
            <article key={a.id} className={cardCls}>
              {a.storage_ref && /^https?:/.test(a.storage_ref) ? (
                <img src={a.storage_ref} alt={a.title || "صورة مصيّرة"}
                  className="h-32 w-full rounded-xl border border-border object-cover" />
              ) : (
                <p className="grid h-32 place-items-center rounded-xl border border-dashed border-border text-sm text-muted-foreground">
                  الصورة لسه من غير مرجع تخزين
                </p>
              )}
              <p className="text-sm text-foreground" dir="auto">{a.title || "صورة مصيّرة"}</p>
              <p className="text-xs text-muted-foreground">
                {a.channel ? `${channelAr(a.channel)} — ` : ""}
                {a.width ? <><bdi>{a.width}×{a.height}</bdi> — </> : null}
                فحص: {ar(a.check_status)}
              </p>
            </article>
          ))}
        </div>
      </DataState>
    </Page>
  );
}
