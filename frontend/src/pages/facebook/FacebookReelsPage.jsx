import React, { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FB } from "@/components/facebook/fbTheme";
import { FbShare } from "@/components/facebook/fbIcons";
import FacebookReelStoryDialog from "@/components/facebook/FacebookReelStoryDialog";
import { fbAge, fetchFacebookReels, fetchFacebookStories, publishFacebookReel, publishFacebookStory } from "@/lib/facebookApi";
import { cn } from "@/lib/utils";
import { useFacebookData } from "./useFacebookData";

const card = "rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.2)]";

function Empty({ children }) {
  return <p className={`${card} p-8 text-center`} style={{ color: FB.text2 }}>{children}</p>;
}

/** Unix seconds (as Meta sends them) or an ISO time, as a short age. */
function ageOf(value, lang) {
  if (!value) return "";
  const n = Number(value);
  return fbAge(Number.isFinite(n) && n > 1e9 ? new Date(n * 1000).toISOString() : value, lang);
}

const reelUrl = (r) => (r?.permalink ? (r.permalink.startsWith("http") ? r.permalink : `https://www.facebook.com${r.permalink}`) : "");
const duration = (seconds) => {
  const s = Math.round(Number(seconds) || 0);
  return s > 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : "";
};

const PlayGlyph = ({ size = 28 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l11-6.5-11-6.5z" /></svg>
);
const ExternalGlyph = ({ size = 22 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 4h6v6M20 4L10 14M9 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-3" /></svg>
);
const LinkGlyph = ({ size = 22 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1.5 1.5M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7L12.5 18.5" /></svg>
);
const CheckGlyph = ({ size = 22 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 12.5l5 5L20 6.5" /></svg>
);

/**
 * The dark 9:16 stage Facebook plays a Reel on, with its action rail on the side.
 * The Pages API hands back a picture and a permalink for a Reel — no playable source, no
 * like/comment counts, and no way to like or comment as the Page — so the rail holds only
 * what really works: open it on Facebook, share its link, copy its link. No dead buttons.
 */
function ReelPlayer({ reel, lang, pageName, pageAvatar }) {
  const ar = lang === "ar";
  const [copied, setCopied] = useState(false);
  useEffect(() => { setCopied(false); }, [reel?.id]);
  if (!reel) return null;
  const url = reelUrl(reel);
  const caption = reel.description || reel.title || (ar ? "ريل بلا وصف" : "Reel without a description");
  const copy = async () => {
    try { await navigator.clipboard.writeText(url); setCopied(true); } catch { /* clipboard blocked: the open button still works */ }
  };
  const share = async () => {
    if (navigator.share) { try { await navigator.share({ url, title: caption }); } catch { /* dismissed */ } }
    else await copy();
  };
  const railBtn = "fb-press grid h-12 w-12 place-items-center rounded-full bg-white/15 text-white backdrop-blur transition-colors hover:bg-white/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white";
  return (
    <div data-testid="fb-reel-player" className="flex shrink-0 items-end gap-2">
      <div className="relative aspect-[9/16] max-h-[calc(100vh-210px)] min-h-[380px] w-[min(400px,calc(100vw-120px),calc((100vh-230px)*9/16))] overflow-hidden rounded-xl bg-black shadow-[0_4px_24px_rgba(0,0,0,0.35)]">
        {reel.picture
          ? <img key={reel.id} src={reel.picture} alt="" className="fb-fade-in absolute inset-0 h-full w-full object-cover" />
          : <span className="absolute inset-0 grid place-items-center text-white/40"><PlayGlyph size={56} /></span>}
        <span aria-hidden="true" className="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-black/75 to-transparent" />
        {url && (
          <a href={url} target="_blank" rel="noopener noreferrer" data-testid="fb-reel-play"
            aria-label={ar ? "تشغيل على فيسبوك" : "Play on Facebook"} title={ar ? "تشغيل على فيسبوك" : "Play on Facebook"}
            className="fb-press absolute inset-0 grid place-items-center text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white">
            <span className="grid h-[72px] w-[72px] place-items-center rounded-full bg-black/45 ps-1 backdrop-blur-sm transition-transform duration-150 hover:scale-110">
              <PlayGlyph size={36} />
            </span>
          </a>
        )}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 p-3 text-white">
          <p className="flex items-center gap-2 text-[15px] font-semibold">
            <span className="grid h-8 w-8 shrink-0 place-items-center overflow-hidden rounded-full bg-[var(--ms-selected)] text-[13px] font-bold text-[var(--fb-link)]">
              {pageAvatar ? <img src={pageAvatar} alt="" className="h-full w-full object-cover" /> : (pageName || "F").slice(0, 1)}
            </span>
            <span className="truncate" dir="auto">{pageName}</span>
          </p>
          <p className="mt-1.5 line-clamp-2 text-[15px] leading-5" dir="auto">{caption}</p>
          <p className="mt-1 text-[13px] text-white/75">
            {ageOf(reel.updated_at, lang)}{reel.length ? ` · ${duration(reel.length)}` : ""}
          </p>
        </div>
      </div>
      {url && (
        <div className="flex flex-col items-center gap-4 pb-1" aria-label={ar ? "إجراءات الريل" : "Reel actions"}>
          <span className="flex flex-col items-center gap-1">
            <a href={url} target="_blank" rel="noopener noreferrer" data-testid="fb-reel-open" className={railBtn}
              aria-label={ar ? "فتح على فيسبوك" : "Open on Facebook"} title={ar ? "فتح على فيسبوك" : "Open on Facebook"}>
              <ExternalGlyph />
            </a>
            <span className="text-[12px] font-medium" style={{ color: FB.text2 }}>{ar ? "فتح" : "Open"}</span>
          </span>
          <span className="flex flex-col items-center gap-1">
            <button type="button" onClick={share} data-testid="fb-reel-share" className={railBtn}
              aria-label={ar ? "مشاركة الرابط" : "Share the link"} title={ar ? "مشاركة الرابط" : "Share the link"}>
              <FbShare size={22} />
            </button>
            <span className="text-[12px] font-medium" style={{ color: FB.text2 }}>{ar ? "مشاركة" : "Share"}</span>
          </span>
          <span className="flex flex-col items-center gap-1">
            <button type="button" onClick={copy} data-testid="fb-reel-copy" className={railBtn}
              aria-label={ar ? "نسخ الرابط" : "Copy the link"} title={ar ? "نسخ الرابط" : "Copy the link"}>
              {copied ? <CheckGlyph /> : <LinkGlyph />}
            </button>
            <span className="text-[12px] font-medium" style={{ color: FB.text2 }} role="status">
              {copied ? (ar ? "اتنسخ" : "Copied") : (ar ? "نسخ" : "Copy")}
            </span>
          </span>
        </div>
      )}
    </div>
  );
}

/** A story in Facebook's gradient ring; archived stories keep a plain grey ring. */
function StoryRing({ story, lang, pageName, pageAvatar }) {
  const ar = lang === "ar";
  const live = story.status !== "ARCHIVED";
  const label = `${story.type === "video" ? (ar ? "ستوري فيديو" : "Video story") : (ar ? "ستوري صورة" : "Photo story")} · ${ageOf(story.created_at, lang)}`;
  const inner = (
    <>
      <span className={cn("block rounded-full", live ? "fb-story-ring" : "bg-[var(--ms-divider)] p-[3px]")}>
        <span className="grid h-[72px] w-[72px] place-items-center overflow-hidden rounded-full bg-[var(--ms-selected)] text-[20px] font-bold text-[var(--fb-link)]">
          {story.type !== "video" && story.url
            ? <img src={story.url} alt="" className="h-full w-full object-cover" />
            : pageAvatar ? <img src={pageAvatar} alt="" className="h-full w-full object-cover" /> : (pageName || "F").slice(0, 1)}
        </span>
      </span>
      <span className="mt-1 block max-w-[84px] truncate text-center text-[12px]" style={{ color: FB.text2 }}>
        {live ? (ar ? "منشور" : "Live") : (ar ? "في الأرشيف" : "Archived")}
      </span>
    </>
  );
  if (!story.url) return <span className="shrink-0" title={label}>{inner}</span>;
  return (
    <a href={story.url} target="_blank" rel="noopener noreferrer" data-testid="fb-story-ring" title={label}
      aria-label={`${label} — ${ar ? "فتح" : "Open"}`}
      className="fb-press shrink-0 rounded-2xl transition-transform hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">
      {inner}
    </a>
  );
}

/** /facebook/reels — the Page's Reels and Stories from Meta, and the way to publish a new one. */
export default function FacebookReelsPage() {
  const { lang, canAct, pageName = "", pageAvatar = "" } = useFacebookData();
  const ar = lang === "ar";
  const qc = useQueryClient();
  const [tab, setTab] = useState("reels");
  const [creating, setCreating] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const reels = useQuery({ queryKey: ["facebook-reels"], queryFn: () => fetchFacebookReels(), enabled: canAct, retry: 0, staleTime: 60 * 1000 });
  const stories = useQuery({ queryKey: ["facebook-stories"], queryFn: fetchFacebookStories, enabled: canAct, retry: 0, staleTime: 60 * 1000 });
  const q = tab === "reels" ? reels : stories;
  const items = q.data || [];
  const selected = (reels.data || []).find((r) => r.id === selectedId) || (reels.data || [])[0] || null;
  const tabBtn = (id, label) => (
    <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`fb-press h-10 flex-1 rounded-lg text-[15px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] ${tab === id ? "bg-[var(--ms-selected)] text-[var(--fb-link)]" : "text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)]"}`}>{label}</button>
  );
  return (
    <div className="h-full overflow-y-auto" data-testid="facebook-reels">
      <div className="mx-auto w-full max-w-[980px] px-3 py-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h1 className="text-[24px] font-bold">{ar ? "الريلز والستوري" : "Reels and Stories"}</h1>
          {canAct && (
            <button type="button" onClick={() => setCreating(tab === "reels" ? "reel" : "story")} className="fb-press h-9 rounded-md px-4 text-[15px] font-semibold text-white transition-colors hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] focus-visible:ring-offset-2" style={{ background: FB.blue }}>
              {tab === "reels" ? (ar ? "ريل جديد" : "New reel") : (ar ? "ستوري جديد" : "New story")}
            </button>
          )}
        </div>
        <div role="tablist" aria-label={ar ? "النوع" : "Type"} className={`${card} mb-3 flex gap-1 p-1`}>
          {tabBtn("reels", ar ? "الريلز" : "Reels")}
          {tabBtn("stories", ar ? "الستوري" : "Stories")}
        </div>
        {!canAct && <Empty>{ar ? "الحساب التجريبي لا يملك صفحة فيسبوك متصلة." : "The demo account has no connected Facebook Page."}</Empty>}
        {canAct && q.isLoading && (
          <div role="status" aria-label={ar ? "جارٍ التحميل" : "Loading"} className="flex flex-wrap gap-3">
            {[0, 1, 2, 3].map((i) => <span key={i} className="fb-skeleton aspect-[9/16] w-[150px] rounded-xl" />)}
          </div>
        )}
        {canAct && q.error && <p role="alert" className={`${card} p-4 text-[14px]`} style={{ color: FB.red }}>{q.error.message || (ar ? "تعذّر التحميل" : "Could not load")}</p>}
        {canAct && !q.isLoading && !q.error && items.length === 0 && <Empty>{tab === "reels" ? (ar ? "لا ريلز منشورة بعد." : "No Reels yet.") : (ar ? "لا ستوري حاليًا." : "No Stories right now.")}</Empty>}

        {canAct && tab === "reels" && items.length > 0 && (
          <div className="flex flex-col items-center gap-4 lg:flex-row lg:items-start lg:justify-center">
            <ReelPlayer reel={selected} lang={lang} pageName={pageName} pageAvatar={pageAvatar} />
            <ul className="grid w-full min-w-0 flex-1 grid-cols-3 gap-2 sm:grid-cols-4 lg:max-w-[520px]" aria-label={ar ? "كل الريلز" : "All Reels"}>
              {items.map((r) => {
                const isSel = selected?.id === r.id;
                return (
                  <li key={r.id}>
                    <button type="button" onClick={() => setSelectedId(r.id)} aria-pressed={isSel} data-testid="fb-reel-thumb"
                      aria-label={r.description || r.title || (ar ? "ريل بلا وصف" : "Reel without a description")}
                      className={cn("group relative block aspect-[9/16] w-full overflow-hidden rounded-lg bg-black text-start transition-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]",
                        isSel && "ring-[3px] ring-[var(--fb-link)] ring-offset-2")}>
                      {r.picture
                        ? <img src={r.picture} alt="" loading="lazy" className="absolute inset-0 h-full w-full object-cover transition-transform duration-200 group-hover:scale-105" />
                        : <span className="absolute inset-0 grid place-items-center text-white/40"><PlayGlyph size={32} /></span>}
                      <span aria-hidden="true" className="absolute inset-0 grid place-items-center bg-black/25 text-white opacity-0 transition-opacity duration-150 group-hover:opacity-100">
                        <PlayGlyph size={34} />
                      </span>
                      <span aria-hidden="true" className="absolute inset-x-0 bottom-0 h-1/3 bg-gradient-to-t from-black/70 to-transparent" />
                      <span className="absolute inset-x-0 bottom-0 line-clamp-2 p-2 text-[12px] font-medium leading-4 text-white" dir="auto">
                        {r.description || r.title || ""}
                      </span>
                      {r.length ? (
                        <span className="absolute end-1.5 top-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[11px] font-semibold text-white" dir="ltr">{duration(r.length)}</span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {canAct && tab === "stories" && items.length > 0 && (
          <>
            <div className={`${card} mb-3 flex gap-4 overflow-x-auto p-4`} aria-label={ar ? "حلقات الستوري" : "Story rings"}>
              {items.map((s) => <StoryRing key={s.id} story={s} lang={lang} pageName={pageName} pageAvatar={pageAvatar} />)}
            </div>
            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
              {items.map((s) => {
                const body = (
                  <>
                    {s.type !== "video" && s.url
                      ? <img src={s.url} alt="" loading="lazy" className="absolute inset-0 h-full w-full object-cover transition-transform duration-200 group-hover:scale-105" />
                      : <span className="absolute inset-0 grid place-items-center bg-[#242526] text-white/50"><PlayGlyph size={36} /></span>}
                    <span aria-hidden="true" className="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-black/75 to-transparent" />
                    <span className="absolute inset-x-0 bottom-0 p-2.5 text-white">
                      <span className="block text-[14px] font-semibold">{s.type === "video" ? (ar ? "ستوري فيديو" : "Video story") : (ar ? "ستوري صورة" : "Photo story")}</span>
                      <span className="block text-[12px] text-white/75">{ageOf(s.created_at, lang)} · {s.status === "ARCHIVED" ? (ar ? "في الأرشيف" : "Archived") : (ar ? "منشور" : "Live")}</span>
                    </span>
                  </>
                );
                const cls = "group relative block aspect-[9/16] w-full overflow-hidden rounded-lg bg-black text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]";
                return (
                  <li key={s.id}>
                    {s.url
                      ? <a href={s.url} target="_blank" rel="noopener noreferrer" className={cls} aria-label={`${s.type === "video" ? (ar ? "ستوري فيديو" : "Video story") : (ar ? "ستوري صورة" : "Photo story")} — ${ar ? "فتح" : "Open"}`}>{body}</a>
                      : <span className={cls}>{body}</span>}
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </div>
      {creating && canAct && (
        <FacebookReelStoryDialog
          kind={creating}
          lang={lang}
          onPublishReel={async (input) => {
            const out = await publishFacebookReel(input);
            qc.invalidateQueries({ queryKey: ["facebook-reels"] });
            return out;
          }}
          onPublishStory={async (input) => {
            const out = await publishFacebookStory(input);
            qc.invalidateQueries({ queryKey: ["facebook-stories"] });
            return out;
          }}
          onClose={() => setCreating(null)}
        />
      )}
    </div>
  );
}
