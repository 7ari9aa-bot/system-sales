import React, { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import FbAvatar from "@/components/facebook/FbAvatar";
import { FB } from "@/components/facebook/fbTheme";
import { cn } from "@/lib/utils";
import { fetchPageActivity, markPageActivityRead } from "@/lib/facebookApi";
import { needsAnswer, useFacebookData } from "./useFacebookData";
import { groupNotifications, headerMenuItems } from "./notificationGroups";

/**
 * The Page's own events, as the server recorded them from the webhook: a new post, an edited post,
 * a deleted post, a reaction, a video and a mention. These used to produce nothing at all, because
 * the screen was rebuilt from the post list.
 *
 * Comments stay where they are (they come from the post list with the author and the text), so the
 * server's comment rows are left out here instead of showing every comment twice.
 */
const FROM_POSTS = new Set(["comment"]);

function usePageActivity() {
  return useQuery({
    queryKey: ["facebook", "activity"],
    queryFn: () => fetchPageActivity({ limit: 100 }),
    staleTime: 60_000,
  });
}

/**
 * The small round badge Facebook pins on a notification's avatar, per kind. Only kinds the
 * Page API/webhook actually delivers get one; anything else gets the bell.
 * (Duplicated in FacebookLayout's notifications panel — this task may not add a shared module.)
 */
const KIND_BADGE = {
  comment: { bg: "var(--fb-link)", label: { ar: "تعليق", en: "Comment" }, path: "M12 3C6.5 3 2 6.6 2 11c0 2.3 1.2 4.4 3.2 5.8L4.5 21l4.3-2c1 .2 2.1.3 3.2.3 5.5 0 10-3.6 10-8S17.5 3 12 3z" },
  mention: { bg: "var(--fb-green)", label: { ar: "إشارة", en: "Mention" }, path: "M12 2a10 10 0 1 0 4 19.3V18a7 7 0 1 1 3-6.2V14a2 2 0 0 1-4 0v-1.5A3.5 3.5 0 1 0 11.5 16 3.5 3.5 0 0 0 15 12.5V9h-2v1.2A5 5 0 1 0 7 12a5 5 0 0 0 5 5c.8 0 1.6-.2 2.3-.6A4 4 0 0 0 19 14v-2.8A10 10 0 0 0 12 2z" },
  reaction: { bg: "#f33e58", label: { ar: "تفاعل", en: "Reaction" }, path: "M12 21s-7.5-4.7-10-9.3C.4 8.6 2.4 5 5.8 5c2 0 3.4 1.1 4.2 2.4h4C14.8 6.1 16.2 5 18.2 5c3.4 0 5.4 3.6 3.8 6.7C19.5 16.3 12 21 12 21z" },
  post: { bg: "var(--fb-link)", label: { ar: "منشور", en: "Post" }, path: "M6 2h9l5 5v15H6V2zm8 1.5V8h4.5L14 3.5zM8 12h8v2H8v-2zm0 4h8v2H8v-2z" },
  post_edit: { bg: "#f7b125", label: { ar: "تعديل منشور", en: "Post edited" }, path: "M3 17.2V21h3.8L17.9 9.9l-3.8-3.8L3 17.2zM20.7 7.1a1 1 0 0 0 0-1.4l-2.4-2.4a1 1 0 0 0-1.4 0l-1.8 1.8 3.8 3.8 1.8-1.8z" },
  post_delete: { bg: "#65676b", label: { ar: "حذف منشور", en: "Post deleted" }, path: "M6 7h12l-1 14H7L6 7zm3-4h6l1 2h4v2H4V5h4l1-2z" },
  video: { bg: "#7b3fe4", label: { ar: "فيديو", en: "Video" }, path: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm6 3.5v7l6-3.5-6-3.5z" },
};

function TypeBadge({ kind, lang }) {
  const b = KIND_BADGE[kind] || { bg: "var(--fb-link)", label: { ar: "إشعار", en: "Notification" }, path: "M18 9a6 6 0 1 0-12 0c0 7-3 8-3 8h18s-3-1-3-8ZM13.7 21a2 2 0 0 1-3.4 0" };
  const label = b.label[lang === "ar" ? "ar" : "en"];
  return (
    <span data-testid={`fb-notif-badge-${kind || "other"}`} title={label}
      className="absolute -bottom-1 -end-1 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white" style={{ background: b.bg }}>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="#fff" aria-hidden="true"><path d={b.path} /></svg>
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** /facebook/activity — Notifications, built from what the API gives: comments on the Page's posts. */
export default function FacebookActivityPage() {
  const { lang, posts, postsLoading, postsError } = useFacebookData();
  const ar = lang === "ar";
  const [onlyUnread, setOnlyUnread] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const navigate = useNavigate();
  const activity = usePageActivity();
  const queryClient = useQueryClient();
  // The read mark is the server's, so one person reading a notification clears it for everyone.
  const markRead = useMutation({
    mutationFn: markPageActivityRead,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["facebook", "activity"] }),
  });
  const [readUpTo] = useState(0);
  const items = useMemo(() => {
    const out = [];
    for (const post of posts) {
      const walk = (list) => list.forEach((c) => { if (!c.isPage) out.push({ comment: c, post, waiting: needsAnswer(c) }); walk(c.replies || []); });
      walk(post.comments || []);
    }
    for (const event of activity.data?.items || []) {
      if (FROM_POSTS.has(event.kind)) continue;
      // groupNotifications reads an item's time and unread-ness from `comment.commentedAt` /
      // `waiting`, so a Page event carries its own time there — otherwise every event sorted
      // as ancient and vanished from the Unread tab.
      out.push({ event, waiting: !event.read, comment: { commentedAt: event.occurred_at } });
    }
    return out;
  }, [posts, activity.data]);
  const { fresh, earlier, hiddenCount } = useMemo(() => groupNotifications(items, { onlyUnread, showAll, readUpTo }), [items, onlyUnread, showAll, readUpTo]);
  const empty = fresh.length === 0 && earlier.length === 0;
  const loading = (postsLoading || activity.isLoading) && empty;

  const rowCls = (unread) => cn(
    "flex items-center gap-3 rounded-lg p-2 transition-colors hover:bg-[var(--fb-hover)] active:bg-[var(--ms-divider)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--fb-link)]",
    unread && "bg-[var(--fb-blue-soft)]/50",
  );
  const eventRow = (event) => {
    const line = event.summary || (ar ? "حدث جديد على الصفحة" : "New activity on the Page");
    const at = event.occurred_at ? new Date(event.occurred_at) : null;
    const when = at && !Number.isNaN(at.getTime()) ? at.toLocaleString(ar ? "ar-EG" : "en-GB") : "";
    const href = event.parent_id ? `/facebook/posts/${encodeURIComponent(event.parent_id)}` : "/facebook/activity";
    return (
      <li key={event.id}>
        <Link to={href} className={rowCls(!event.read)}>
          <span className="relative shrink-0"><FbAvatar src="" name={event.actor_name || ""} size="h-14 w-14" /><TypeBadge kind={event.kind} lang={lang} /></span>
          <span className="min-w-0 flex-1 text-[15px] leading-5" style={{ color: event.read ? FB.text2 : FB.text }}>
            <span dir="auto">{line}</span>
            {event.actor_name && <span dir="auto"> — <b>{event.actor_name}</b></span>}
            <span className="mt-0.5 block text-[13px] font-medium" style={{ color: event.read ? FB.text2 : FB.blue }}>{when}</span>
          </span>
          {!event.read && <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: FB.blue }} role="img" aria-label={ar ? "غير مقروء" : "Unread"} />}
        </Link>
      </li>
    );
  };
  const row = ({ comment, post, waiting, event }) => {
    if (event) return eventRow(event);
    // A mention arrives from Meta as ids only (no author name, no text), so it must not render as
    // an empty "commented:" line — same rule the Instagram activity row already follows.
    const mention = !comment.text && !comment.author;
    return (
    <li key={comment.id}>
      <Link to={`/facebook/posts/${encodeURIComponent(post.id)}`} className={rowCls(waiting)}>
        <span className="relative shrink-0"><FbAvatar src="" name={comment.author} size="h-14 w-14" /><TypeBadge kind={mention ? "mention" : "comment"} lang={lang} /></span>
        <span className="min-w-0 flex-1 text-[15px] leading-5" style={{ color: waiting ? FB.text : FB.text2 }}>
          {mention ? (
            <span className="font-semibold">{ar ? "أشار إليك أحدهم" : "Someone mentioned you"}</span>
          ) : (
            <span dir="auto"><b>{comment.author}</b> {ar ? "علّق:" : "commented:"} <span dir="auto">{comment.text}</span></span>
          )}
          <span className="mt-0.5 block text-[13px] font-medium" style={{ color: waiting ? FB.blue : FB.text2 }}>{comment.timeLabel}</span>
        </span>
        {waiting && !mention && <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: FB.blue }} role="img" aria-label={ar ? "بانتظار ردك" : "Waiting for your reply"} />}
      </Link>
    </li>
    );
  };
  const tab = (active) => cn("fb-press rounded-full px-3 py-1.5 text-[15px] font-semibold transition-colors", active ? "bg-[var(--ms-selected)] text-[var(--fb-link)]" : "text-[var(--ms-text)] hover:bg-[var(--fb-hover)]");

  return (
    <div className="h-full overflow-y-auto" data-testid="facebook-activity">
      <div className="mx-auto my-4 w-full max-w-[680px] rounded-lg bg-white p-3 shadow-[0_1px_2px_rgba(0,0,0,0.2)]">
        <div className="relative flex items-center justify-between">
          <h1 className="px-1 text-[24px] font-bold">{ar ? "الإشعارات" : "Notifications"}</h1>
          <button type="button" aria-label={ar ? "خيارات" : "Options"} aria-haspopup="menu" aria-expanded={menuOpen} data-testid="fb-notif-menu" onClick={() => setMenuOpen((v) => !v)} className="fb-press grid h-9 w-9 place-items-center rounded-full text-[20px] font-bold leading-none transition-colors hover:bg-[var(--fb-hover)]" style={{ color: FB.text }}>⋯</button>
          {menuOpen && (
            <ul role="menu" className="fb-pop absolute end-0 top-10 z-10 min-w-[220px] rounded-lg bg-white p-2 shadow-[0_2px_12px_rgba(0,0,0,0.2)]">
              {headerMenuItems(lang).map((m) => (
                <li key={m.id} role="none">
                  <button type="button" role="menuitem" className="fb-press w-full rounded-md px-3 py-2 text-start text-[15px] font-semibold transition-colors hover:bg-[var(--fb-hover)]" onClick={() => {
                    setMenuOpen(false);
                    if (m.id === "markAllRead") markRead.mutate(); else navigate(m.to);
                  }}>{m.label}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="mb-2 mt-1 flex gap-1" role="tablist">
          <button type="button" role="tab" aria-selected={!onlyUnread} className={tab(!onlyUnread)} onClick={() => setOnlyUnread(false)}>{ar ? "الكل" : "All"}</button>
          <button type="button" role="tab" aria-selected={onlyUnread} className={tab(onlyUnread)} onClick={() => setOnlyUnread(true)}>{ar ? "غير مقروءة" : "Unread"}</button>
        </div>
        {activity.isError && !postsError && (
          <p role="alert" className="mb-2 text-[14px]" style={{ color: FB.red }}>
            {ar ? "تعذّر تحميل إشعارات الصفحة." : "Could not load the Page notifications."}
          </p>
        )}
        {postsError && <p role="alert" className="mb-2 text-[14px]" style={{ color: FB.red }}>{postsError}</p>}
        {loading && (
          <div role="status" aria-label={ar ? "جارٍ التحميل" : "Loading"} className="space-y-1">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex items-center gap-3 p-2">
                <span className="fb-skeleton h-14 w-14 shrink-0 rounded-full" />
                <span className="min-w-0 flex-1 space-y-2">
                  <span className="fb-skeleton block h-3 w-4/5 rounded" />
                  <span className="fb-skeleton block h-3 w-2/5 rounded" />
                </span>
              </div>
            ))}
          </div>
        )}
        {!loading && !postsError && empty && (
          <p className="p-8 text-center text-[15px]" style={{ color: FB.text2 }}>
            {onlyUnread ? (ar ? "لا توجد إشعارات غير مقروءة." : "No unread notifications.") : (ar ? "عندما يعلّق أحد على منشورات الصفحة ستراه هنا." : "When someone comments on the Page's posts, you'll see it here.")}
          </p>
        )}
        {fresh.length > 0 && (<><h2 className="px-1 pb-1 pt-2 text-[17px] font-semibold">{ar ? "جديدة" : "New"}</h2><ul>{fresh.map(row)}</ul></>)}
        {earlier.length > 0 && (<><h2 className="px-1 pb-1 pt-2 text-[17px] font-semibold">{ar ? "الأقدم" : "Earlier"}</h2><ul>{earlier.map(row)}</ul></>)}
        {hiddenCount > 0 && (
          <button type="button" onClick={() => setShowAll(true)} className="fb-press mt-2 w-full rounded-md bg-[var(--ms-divider)] py-2 text-[15px] font-semibold transition-colors hover:bg-[var(--fb-hover-2)]">
            {ar ? "عرض الإشعارات السابقة" : "See previous notifications"}
          </button>
        )}
      </div>
    </div>
  );
}
