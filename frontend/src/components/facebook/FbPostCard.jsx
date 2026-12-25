import React, { useEffect, useRef, useState } from "react";
import FbAvatar from "@/components/facebook/FbAvatar";
import FbComment from "@/components/facebook/FbComment";
import { FB } from "@/components/facebook/fbTheme";
import FbReactionSummary from "@/components/facebook/FbReactionSummary";
import { FbComment as CommentIcon, FbGlobe, FbLike, FbShare } from "@/components/facebook/fbIcons";
import { COMMENT_SORTS, commentWindow, setFacebookPostHidden, setFacebookPostPinned, sortComments } from "@/lib/facebookApi";
import { cn } from "@/lib/utils";

/** Facebook draws the order menu once the thread is fully open, never above a folded one. */
export const commentSortShown = (comments, hidden) => (comments || []).length > 1 && hidden === 0;

const countAll = (comments) => (comments || []).reduce((n, c) => n + 1 + (c.replies || []).length, 0);

/** Facebook only draws the Post button in a comment box once there is something to post; an empty
 *  box is just the placeholder and the picture icons. */
export const commentSubmitShown = (draft) => String(draft || "").trim().length > 0;

/** What a screen reader hears on the Comment action: Facebook puts the thread's count on that button,
 *  so the count belongs in its name too ("Comment, 3 comments"). */
export function commentActionLabel(count, lang) {
  const ar = lang === "ar";
  if (!(count > 0)) return ar ? "تعليق" : "Comment";
  if (ar) return `تعليق، ${count === 1 ? "تعليق واحد" : `${count} تعليقات`}`;
  return `Comment, ${count} ${count === 1 ? "comment" : "comments"}`;
}

/** A Page post as Facebook draws it: header, text, picture, counts, Like / Comment, then the comments. */
export default function FbPostCard({ post, pageName, pageAvatar, lang, actions, onEdited, onDeleted, onOpenInsights }) {
  const ar = lang === "ar";
  const [liked, setLiked] = useState(false);
  const [commenting, setCommenting] = useState(false);
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(post.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState(false);
  const [steps, setSteps] = useState(0);
  const [sort, setSort] = useState("relevant");
  const [sortOpen, setSortOpen] = useState(false);
  // One pin action, matching the post's actual state (live defect: pin and
  // unpin were both offered). Local state flips only after the API confirms.
  const [pinned, setPinned] = useState(Boolean(post.isPinned ?? post.pinned));
  const menuRef = useRef(null);
  useEffect(() => {
    if (!menu && !sortOpen) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { setMenu(false); setSortOpen(false); } };
    const onDown = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) { setMenu(false); setSortOpen(false); } };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDown, true); };
  }, [menu, sortOpen]);
  const total = Math.max(post.commentsCount || 0, countAll(post.comments));
  const ordered = sortComments(post.comments, sort);
  const win = commentWindow(ordered, steps);

  const run = async (fn, after) => {
    setBusy(true);
    setError("");
    try { await fn(); after?.(); } catch (e) { setError(e?.message || (ar ? "تعذّر التنفيذ" : "That did not go through")); } finally { setBusy(false); }
  };
  const like = () => run(async () => { await actions.like(post.id, !liked); setLiked((v) => !v); });
  const sendComment = (event) => {
    event.preventDefault();
    const value = draft.trim();
    if (!value || busy) return;
    run(() => actions.comment(post.id, value), () => { setDraft(""); });
  };
  const saveEdit = (event) => {
    event.preventDefault();
    if (!text.trim() || busy) return;
    run(() => actions.edit(post.id, text), () => { setEditing(false); onEdited?.(); });
  };
  const remove = () => {
    setMenu(false);
    if (window.confirm(ar ? "حذف هذا المنشور من الصفحة نهائيًا؟" : "Delete this post from the Page for good?")) run(() => actions.removePost(post.id), onDeleted);
  };
  const item = "flex w-full items-center gap-2 rounded-md px-3 py-2 text-start text-[15px] font-semibold hover:bg-[var(--fb-hover)]";
  const reactionsShown = post.reactions + (liked ? 1 : 0);
  return (
    <article className="rounded-lg bg-white shadow-[0_1px_2px_rgba(0,0,0,0.2)]" aria-label={ar ? "منشور" : "Post"}>
      <header className="flex items-start gap-2 px-4 pt-3">
        <FbAvatar src={pageAvatar} name={pageName} size="h-10 w-10" />
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[15px] font-semibold leading-tight">{pageName}</h3>
          <p className="flex items-center gap-1 text-[13px]" style={{ color: FB.text2 }}>
            {post.permalink ? <a href={post.permalink} target="_blank" rel="noreferrer noopener" className="hover:underline">{post.timeLabel}</a> : post.timeLabel}
            <span aria-hidden="true">·</span><FbGlobe size={12} />
          </p>
        </div>
        <div className="relative" ref={menuRef}>
          <button type="button" onClick={() => setMenu((v) => !v)} aria-haspopup="menu" aria-expanded={menu} aria-label={ar ? "خيارات المنشور" : "Post options"} className="grid h-9 w-9 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)]"><span className="text-[20px] leading-none">⋯</span></button>
          {menu && (
            <div role="menu" className="absolute end-0 top-10 z-20 w-56 rounded-lg bg-white p-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
              <button role="menuitem" type="button" className={item} onClick={() => { setMenu(false); setEditing(true); setText(post.text); }}>{ar ? "تعديل المنشور" : "Edit post"}</button>
              {pinned
                ? <button role="menuitem" type="button" data-testid="fb-post-unpin" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostPinned(post.id, false), () => setPinned(false)); }}>{ar ? "إلغاء التثبيت" : "Unpin post"}</button>
                : <button role="menuitem" type="button" data-testid="fb-post-pin" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostPinned(post.id, true), () => setPinned(true)); }}>{ar ? "تثبيت المنشور" : "Pin post"}</button>}
              <button role="menuitem" type="button" data-testid="fb-post-hide" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostHidden(post.id, true), onDeleted); }}>{ar ? "إخفاء المنشور" : "Hide post"}</button>
              <button role="menuitem" type="button" className={item} onClick={() => { setMenu(false); onOpenInsights?.(post); }}>{ar ? "عرض الإحصاءات" : "View insights"}</button>
              <button role="menuitem" type="button" className={cn(item, "text-[var(--ms-danger)]")} onClick={remove}>{ar ? "حذف المنشور" : "Delete post"}</button>
            </div>
          )}
        </div>
      </header>
      {editing ? (
        <form onSubmit={saveEdit} className="px-4 py-3">
          <textarea autoFocus value={text} onChange={(e) => setText(e.target.value)} rows={4} dir="auto" aria-label={ar ? "نص المنشور" : "Post text"} className="w-full resize-none rounded-lg border p-3 text-[15px] outline-none focus:border-[var(--fb-link)]" style={{ borderColor: FB.border }} />
          <p className="mt-1 text-[12px]" style={{ color: FB.text2 }}>{ar ? "فيسبوك يسمح بتعديل المنشورات التي نُشرت من هذا التطبيق فقط." : "Facebook only lets an app edit posts that app published."}</p>
          <div className="mt-2 flex justify-end gap-2">
            <button type="button" onClick={() => setEditing(false)} className="rounded-md px-4 py-1.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)]">{ar ? "إلغاء" : "Cancel"}</button>
            <button type="submit" disabled={!text.trim() || busy} className="rounded-md px-4 py-1.5 text-[15px] font-semibold text-white disabled:bg-[var(--ms-divider)] disabled:text-[var(--fb-icon)]" style={{ background: FB.blue }}>{ar ? "حفظ" : "Save"}</button>
          </div>
        </form>
      ) : post.text ? <p dir="auto" className="whitespace-pre-wrap break-words px-4 pb-3 pt-2 text-[15px] leading-[1.33]">{post.text}</p> : <div className="h-2" />}
      {post.picture && <img src={post.picture} alt="" loading="lazy" className="max-h-[560px] w-full bg-[#f2f4f7] object-cover" />}
      <div data-testid="fb-engagement-row" className="mx-4 flex items-center gap-4 border-b py-2.5 text-[15px]" style={{ borderColor: FB.divider, color: FB.text2 }}>
        {reactionsShown > 0 && <FbReactionSummary objectId={post.id} total={reactionsShown} lang={lang} />}
        <button type="button" data-testid="fb-comment-action" aria-pressed={commenting} aria-label={commentActionLabel(total, lang)} onClick={() => setCommenting((v) => !v)} className="inline-flex items-center gap-1.5 rounded-sm hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]"><CommentIcon size={18} />{total > 0 && <span data-testid="fb-comment-count" aria-hidden="true">{total}</span>}</button>
        <span data-testid="fb-share-mark" aria-hidden={(post.sharesCount || 0) > 0 ? undefined : "true"} className="inline-flex items-center gap-1.5">{(post.sharesCount || 0) > 0 && <span data-testid="fb-share-count">{post.sharesCount}<span className="sr-only">{ar ? (post.sharesCount === 1 ? "مشاركة" : "مشاركات") : post.sharesCount === 1 ? "share" : "shares"}</span></span>}<FbShare size={18} /></span>
        <button type="button" aria-label={ar ? "أعجبني" : "Like"} aria-pressed={liked} disabled={busy} onClick={like} className={cn("ms-auto grid h-8 w-8 place-items-center rounded-full hover:bg-[var(--fb-hover)] disabled:opacity-60", liked ? "text-[var(--fb-link)]" : "text-[var(--ms-secondary)]")}><FbLike filled={liked} size={20} /></button>
      </div>
      {error && <p role="alert" className="px-4 pt-2 text-[13px]" style={{ color: FB.red }}>{error}</p>}
      <div className="space-y-3 px-4 py-3">
        {commentSortShown(post.comments, win.hidden) && (
          <div className="relative">
            <button type="button" data-testid="fb-comment-sort" aria-haspopup="menu" aria-expanded={sortOpen} onClick={() => setSortOpen((v) => !v)} className="inline-flex items-center gap-1 rounded-md px-1 py-0.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">
              {COMMENT_SORTS.find((x) => x.id === sort)[ar ? "ar" : "en"]}
              <span aria-hidden="true" className="text-[11px]">▾</span>
            </button>
            {sortOpen && (
              <div role="menu" className="absolute start-0 top-8 z-20 w-56 rounded-lg bg-white p-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
                {COMMENT_SORTS.map((x) => (
                  <button key={x.id} role="menuitemradio" aria-checked={sort === x.id} type="button" onClick={() => { setSort(x.id); setSortOpen(false); setSteps(0); }} className={cn(item, sort === x.id && "bg-[var(--ms-selected)] text-[var(--fb-link)]")}>{x[ar ? "ar" : "en"]}</button>
                ))}
              </div>
            )}
          </div>
        )}
        {win.hidden > 0 && (
          <button type="button" onClick={() => setSteps((n) => n + 1)} className="block text-[15px] font-semibold hover:underline focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]" style={{ color: FB.text2 }}>
            {ar ? "عرض المزيد من التعليقات" : "View more comments"}
          </button>
        )}
        {win.shown.map((c) => <FbComment key={c.id} comment={c} postId={post.id} pageName={pageName} pageAvatar={pageAvatar} lang={lang} actions={actions} />)}
        {(post.comments || []).length === 0 && (
          <div className="py-4 text-center" style={{ color: FB.text2 }}>
            <p className="text-[17px] font-bold">{ar ? "لا توجد تعليقات حتى الآن" : "No comments yet"}</p>
            <p className="text-[15px]">{ar ? "كن أول من يعلّق" : "Be the first to comment"}</p>
          </div>
        )}
        <form onSubmit={sendComment} className="flex items-center gap-2">
          <FbAvatar src={pageAvatar} name={pageName} size="h-8 w-8" />
          <div className="flex min-w-0 flex-1 items-center rounded-full px-3" style={{ background: FB.bubble }}>
            <input autoFocus={commenting} value={draft} onChange={(e) => setDraft(e.target.value)} disabled={busy} dir="auto" aria-label={ar ? "اكتب تعليقًا" : "Write a comment"} placeholder={ar ? `التعليق باسم ${pageName}...` : `Comment as ${pageName}...`} className="min-w-0 flex-1 bg-transparent py-2 text-[15px] outline-none placeholder:text-[var(--ms-secondary)]" />
            {commentSubmitShown(draft) && (
              <button type="submit" data-testid="fb-comment-submit" disabled={busy} className="px-1 text-[14px] font-semibold text-[var(--fb-link)] disabled:text-[var(--fb-icon)]">{ar ? "نشر" : "Post"}</button>
            )}
          </div>
        </form>
      </div>
    </article>
  );
}
