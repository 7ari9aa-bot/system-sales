import React, { useMemo, useState } from "react";
import { NavLink, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import FbAvatar from "@/components/facebook/FbAvatar";
import FbPostCard from "@/components/facebook/FbPostCard";
import { FB } from "@/components/facebook/fbTheme";
import { FbClock, FbPhoto } from "@/components/facebook/fbIcons";
import { fbAge, fetchFacebookStories, fetchScheduled } from "@/lib/facebookApi";
import FacebookNewPostDialog from "@/components/facebook/FacebookNewPostDialog";
import FacebookPageTools from "@/components/facebook/FacebookPageTools";
import { useFacebookData } from "./useFacebookData";
import "@/components/facebook/facebook.css";

function Scheduled({ lang, enabled }) {
  const ar = lang === "ar";
  const q = useQuery({ queryKey: ["facebook-scheduled"], queryFn: fetchScheduled, enabled, retry: 1 });
  const items = q.data || [];
  if (!items.length) return null;
  const when = (s) => (s ? new Date(Number(s) * 1000 || s).toLocaleString(ar ? "ar-EG" : "en-GB", { dateStyle: "medium", timeStyle: "short" }) : "");
  return (
    <section aria-label={ar ? "منشورات مجدولة" : "Scheduled posts"} className="rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
      <h2 className="mb-2 flex items-center gap-2 text-[17px] font-bold"><FbClock size={18} />{ar ? "منشورات مجدولة" : "Scheduled posts"}</h2>
      <ul className="space-y-2">
        {items.map((p) => (
          <li key={p.id} className="rounded-lg p-3 text-[15px]" style={{ background: FB.bg }}>
            <p dir="auto" className="line-clamp-3 whitespace-pre-wrap">{p.message || (ar ? "(بدون نص)" : "(no text)")}</p>
            <p className="mt-1 text-[13px]" style={{ color: FB.text2 }}>{when(p.scheduled_for)}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The Page's live stories as Facebook's ring row. Only real stories draw a ring;
 *  with none (or no connected Page) the row is simply not there. */
function StoryRings({ lang, enabled, pageName, pageAvatar }) {
  const ar = lang === "ar";
  const q = useQuery({ queryKey: ["facebook-stories"], queryFn: fetchFacebookStories, enabled, retry: 0, staleTime: 60 * 1000 });
  const items = (q.data || []).filter((s) => s.status !== "ARCHIVED");
  if (enabled && q.isLoading) {
    return (
      <section aria-label={ar ? "الستوري" : "Stories"} aria-busy="true" className="flex gap-4 overflow-hidden rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className="flex shrink-0 flex-col items-center gap-1.5">
            <span aria-hidden="true" className="fb-skeleton block h-16 w-16 !rounded-full" />
            <span aria-hidden="true" className="fb-skeleton block h-3 w-12" />
          </span>
        ))}
      </section>
    );
  }
  if (!items.length) return null;
  return (
    <section aria-label={ar ? "الستوري" : "Stories"} className="overflow-x-auto rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
      <ul className="flex gap-4">
        {items.map((s) => {
          const inner = (
            <>
              <span className="fb-story-ring"><FbAvatar src={pageAvatar} name={pageName} size="h-16 w-16" /></span>
              <span className="max-w-[76px] truncate text-[12px] font-semibold">{pageName}</span>
              <span className="text-[11px]" style={{ color: FB.text2 }}>{fbAge(s.created_at, lang)}</span>
            </>
          );
          return (
            <li key={s.id} className="shrink-0">
              {s.url ? (
                <a href={s.url} target="_blank" rel="noreferrer noopener" aria-label={ar ? "فتح الستوري على فيسبوك" : "Open the story on Facebook"} className="fb-press flex flex-col items-center gap-1 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">{inner}</a>
              ) : (
                <span className="flex flex-col items-center gap-1">{inner}</span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** A post-shaped skeleton: Facebook shows these while the feed loads, never "Loading...". */
function PostSkeleton({ lang }) {
  const ar = lang === "ar";
  return (
    <article aria-hidden="true" className="rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
      <div className="flex items-center gap-2 px-4 pt-3">
        <span className="fb-skeleton block h-10 w-10 !rounded-full" />
        <span className="space-y-1.5">
          <span className="fb-skeleton block h-3.5 w-32" />
          <span className="fb-skeleton block h-3 w-16" />
        </span>
      </div>
      <div className="space-y-2 px-4 py-3">
        <span className="fb-skeleton block h-3.5 w-full" />
        <span className="fb-skeleton block h-3.5 w-4/5" />
      </div>
      <span className="fb-skeleton block h-[220px] w-full !rounded-none" />
      <div className="flex gap-2 px-4 py-3">
        <span className="fb-skeleton block h-8 flex-1" />
        <span className="fb-skeleton block h-8 flex-1" />
        <span className="fb-skeleton block h-8 flex-1" />
      </div>
      <span className="sr-only">{ar ? "جارٍ تحميل المنشورات" : "Loading posts"}</span>
    </article>
  );
}

/** The Page's own header as Facebook draws it: cover, overlapping avatar, name,
 *  category and follower counts, then the tab row (each tab a real screen). */
function PageHeader({ lang, page, pageName, pageAvatar, canAct, postsLoading, onRefresh }) {
  const ar = lang === "ar";
  const cover = page?.cover?.source || "";
  const verified = /verified/.test(page?.verification_status || "") && !/not_verified/.test(page?.verification_status || "");
  const facts = [
    page?.category,
    page?.followers_count != null ? `${page.followers_count.toLocaleString(ar ? "ar-EG" : "en-GB")} ${ar ? "متابع" : "followers"}` : null,
    page?.fan_count != null ? `${page.fan_count.toLocaleString(ar ? "ar-EG" : "en-GB")} ${ar ? "إعجاب" : "likes"}` : null,
  ].filter(Boolean);
  const tabs = [
    { to: "/facebook/posts", ar: "المنشورات", en: "Posts", end: true },
    { to: "/facebook/reels", ar: "الريلز والستوري", en: "Reels & Stories" },
    { to: "/facebook/activity", ar: "النشاط", en: "Activity" },
    { to: "/facebook/insights", ar: "الإحصاءات", en: "Insights" },
  ];
  return (
    <section className="overflow-hidden rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
      {cover
        ? <img src={cover} alt="" className="fb-fade-in h-[170px] w-full object-cover sm:h-[220px]" />
        : <div aria-hidden="true" className="h-[110px] w-full sm:h-[140px]" style={{ background: "linear-gradient(135deg, var(--fb-link), #42a5f5 55%, #90caf9)" }} />}
      <div className="px-4">
        <div className="-mt-10 flex flex-wrap items-end gap-3 sm:-mt-12">
          <span className="rounded-full bg-white p-1 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
            <FbAvatar src={pageAvatar} name={pageName} size="h-24 w-24 sm:h-[120px] sm:w-[120px]" />
          </span>
          <div className="min-w-0 flex-1 pb-1">
            <h1 className="flex items-center gap-1.5 text-[24px] font-bold leading-tight sm:text-[28px]">
              <span className="truncate">{pageName || (ar ? "الصفحة" : "Page")}</span>
              {verified && <span aria-label={ar ? "صفحة موثّقة" : "Verified Page"} title={ar ? "صفحة موثّقة" : "Verified Page"} className="grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-bold text-white" style={{ background: FB.blue }}>✓</span>}
            </h1>
            {facts.length > 0 && <p className="truncate text-[14px] font-semibold" style={{ color: FB.text2 }}>{facts.join(" · ")}</p>}
            {page?.about && <p dir="auto" className="line-clamp-2 text-[14px]" style={{ color: FB.text2 }}>{page.about}</p>}
          </div>
          {canAct && <button type="button" onClick={onRefresh} disabled={postsLoading} className="fb-press mb-1 rounded-md bg-[var(--ms-divider)] px-3 py-1.5 text-[14px] font-semibold hover:bg-[var(--fb-hover-2)] disabled:opacity-60">{postsLoading ? (ar ? "جارٍ التحديث..." : "Refreshing...") : (ar ? "تحديث" : "Refresh")}</button>}
        </div>
        <nav aria-label={ar ? "أقسام الصفحة" : "Page sections"} className="mt-3 flex gap-1 overflow-x-auto border-t" style={{ borderColor: FB.divider }}>
          {tabs.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) => `fb-press relative whitespace-nowrap rounded-md px-3 py-2.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] ${isActive ? "text-[var(--fb-link)]" : ""}`}
              style={({ isActive }) => (isActive ? undefined : { color: FB.text2 })}
            >
              {({ isActive }) => (
                <>
                  {ar ? t.ar : t.en}
                  {isActive && <span aria-hidden="true" className="absolute inset-x-1 bottom-0 h-[3px] rounded-t-full" style={{ background: FB.blue }} />}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>
    </section>
  );
}

/** The Page's feed: its real posts, newest first, with comments under each. */
export default function FacebookPostsPage() {
  const { lang, live, posts, postsLoading, pageName, pageAvatar, page, canAct } = useFacebookData();
  const { postId } = useParams();
  const [insights, setInsights] = useState(null);
  const [creating, setCreating] = useState("");
  const ar = lang === "ar";
  const shown = useMemo(() => (postId ? posts.filter((p) => p.id === postId) : posts), [posts, postId]);
  const actions = live;
  const composerBtn = "fb-press flex flex-1 items-center justify-center gap-2 rounded-md py-1.5 text-[14px] font-semibold hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]";
  return (
    <div className="h-full overflow-y-auto overscroll-contain" data-testid="facebook-posts">
      <div className="mx-auto w-full max-w-[680px] space-y-4 px-3 py-4">
        <PageHeader lang={lang} page={page} pageName={pageName} pageAvatar={pageAvatar} canAct={canAct} postsLoading={postsLoading} onRefresh={live.refresh} />
        <StoryRings lang={lang} enabled={canAct} pageName={pageName} pageAvatar={pageAvatar} />
        {canAct && (
          <section className="rounded-lg bg-white px-4 pb-2 pt-3 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
            <button type="button" data-testid="fb-create-post" onClick={() => setCreating("text")} className="fb-press flex w-full items-center gap-3 text-start">
              <FbAvatar src={pageAvatar} name={pageName} size="h-10 w-10" />
              <span className="flex-1 rounded-full bg-[var(--ms-hover)] px-4 py-2.5 text-[15px] hover:bg-[var(--fb-hover)]" style={{ color: FB.text2 }}>{ar ? "اكتب منشورًا للصفحة…" : "Write a post for the Page…"}</span>
            </button>
            <div className="mt-3 flex gap-1 border-t pt-1" style={{ borderColor: FB.divider, color: FB.text2 }}>
              <button type="button" onClick={() => setCreating("photo")} className={composerBtn}><span className="text-[#45bd62]"><FbPhoto size={22} /></span>{ar ? "صورة" : "Photo"}</button>
              <button type="button" onClick={() => setCreating("link")} className={composerBtn}><span aria-hidden="true" className="text-[18px] leading-none text-[var(--fb-link)]">🔗</span>{ar ? "رابط" : "Link"}</button>
              <button type="button" onClick={() => setCreating("schedule")} className={composerBtn}><span className="text-[#8a3ffc]"><FbClock size={22} /></span>{ar ? "جدولة" : "Schedule"}</button>
            </div>
          </section>
        )}
        {canAct && <FacebookPageTools lang={lang} />}
        <Scheduled lang={lang} enabled={canAct} />
        {shown.map((post) => (
          <FbPostCard key={post.id} post={post} pageName={pageName} pageAvatar={pageAvatar} lang={lang} actions={actions} onOpenInsights={setInsights} />
        ))}
        {!postsLoading && shown.length === 0 && (
          <p className="rounded-lg bg-white p-8 text-center text-[15px] shadow-[0_1px_2px_rgba(0,0,0,0.2)]" style={{ color: FB.text2 }}>
            {canAct ? (ar ? "لا توجد منشورات بعد. اضغط + لإنشاء أول منشور." : "No posts yet. Press + to create the first one.") : (ar ? "الحساب التجريبي لا يملك صفحة فيسبوك متصلة." : "The demo account has no connected Facebook Page.")}
          </p>
        )}
        {postsLoading && shown.length === 0 && (
          <div role="status" aria-busy="true" aria-label={ar ? "جارٍ تحميل المنشورات" : "Loading posts"} className="space-y-4">
            <PostSkeleton lang={lang} />
            <PostSkeleton lang={lang} />
          </div>
        )}
      </div>
      {creating && canAct && <FacebookNewPostDialog lang={lang} pageName={pageName} pageAvatar={pageAvatar} initialMode={creating === "text" ? "" : creating} onPublish={live.publish} onClose={() => setCreating("")} />}
      {insights && <FbPostInsightsDialog post={insights} lang={lang} onClose={() => setInsights(null)} />}
    </div>
  );
}

function FbPostInsightsDialog({ post, lang, onClose }) {
  const ar = lang === "ar";
  const q = useQuery({ queryKey: ["facebook-post-insights", post.id], queryFn: () => import("@/lib/facebookApi").then((m) => m.fetchFacebookPostInsights(post.id)), retry: 0 });
  const rows = (q.data || []).map((m) => ({ name: m.name, value: m.values?.[0]?.value }));
  const label = {
    post_media_view: ar ? "مرات العرض" : "Views",
    post_reactions_like_total: ar ? "إعجاب" : "Like",
    post_reactions_love_total: ar ? "حب" : "Love",
    post_reactions_wow_total: ar ? "واو" : "Wow",
    post_reactions_haha_total: ar ? "هاها" : "Haha",
    post_reactions_sorry_total: ar ? "حزين" : "Sad",
    post_reactions_anger_total: ar ? "غاضب" : "Angry",
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={ar ? "إحصاءات المنشور" : "Post insights"} dir={ar ? "rtl" : "ltr"} className="fixed inset-0 z-50 grid place-items-center bg-white/80 p-3" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="fb-pop w-full max-w-[420px] rounded-xl bg-white p-4 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
        <div className="mb-3 flex items-center justify-between"><h2 className="text-[18px] font-bold">{ar ? "إحصاءات المنشور" : "Post insights"}</h2><button type="button" onClick={onClose} aria-label={ar ? "إغلاق" : "Close"} className="fb-press grid h-8 w-8 place-items-center rounded-full bg-[var(--ms-divider)] text-[18px] leading-none">×</button></div>
        {q.isLoading && (
          <div role="status" aria-busy="true" aria-label={ar ? "جارٍ تحميل الإحصاءات" : "Loading insights"} className="space-y-3 py-1">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} aria-hidden="true" className="flex items-center justify-between">
                <span className="fb-skeleton block h-3.5 w-24" />
                <span className="fb-skeleton block h-3.5 w-10" />
              </div>
            ))}
          </div>
        )}
        {q.error && <p role="alert" style={{ color: FB.red }}>{q.error.message || (ar ? "تعذّر تحميل الإحصاءات" : "Could not load insights")}</p>}
        {q.data && rows.length === 0 && <p style={{ color: FB.text2 }}>{ar ? "لا توجد بيانات بعد. قد تتأخر الأرقام حتى 48 ساعة." : "No data yet. Numbers can take up to 48 hours."}</p>}
        <dl className="divide-y" style={{ borderColor: FB.divider }}>
          {rows.map((r) => <div key={r.name} className="flex justify-between py-2 text-[15px]"><dt>{label[r.name] || r.name}</dt><dd className="font-semibold">{r.value == null ? "—" : Number(r.value).toLocaleString(ar ? "ar-EG" : "en-GB")}</dd></div>)}
        </dl>
      </div>
    </div>
  );
}
