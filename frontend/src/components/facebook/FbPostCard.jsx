import React, { useEffect, useRef, useState } from "react";
import FbAvatar from "@/components/facebook/FbAvatar";
import FbComment from "@/components/facebook/FbComment";
import { FB } from "@/components/facebook/fbTheme";
import FbReactionSummary, { FbReactionStrip } from "@/components/facebook/FbReactionSummary";
import { FbComment as CommentIcon, FbGlobe, FbLike, FbShare } from "@/components/facebook/fbIcons";
import { COMMENT_SORTS, commentWindow, fetchReactionBreakdown, setFacebookPostHidden, setFacebookPostPinned, sortComments } from "@/lib/facebookApi";
import { cn } from "@/lib/utils";

/** Facebook draws the order menu once the thread is fully open, never above a folded one. */
export const commentSortShown = (comments, hidden) => (comments || []).length > 1 && hidden === 0;

const countAll = (comments) => (comments || []).reduce((n, c) => n + 1 + (c.replies || []).length, 0);

/** Facebook only draws the Post button in a comment box once there is something to post; an empty
 *  box is just the placeholder and the picture icons. A picture link alone is something to post:
 *  Meta takes a comment with an attachment_url and no text. */
export const commentSubmitShown = (draft, attachmentUrl = "") =>
  String(draft || "").trim().length > 0 || String(attachmentUrl || "").trim().length > 0;

/** What a screen reader hears on the Comment action: Facebook puts the thread's count on that button,
 *  so the count belongs in its name too ("Comment, 3 comments"). */
export function commentActionLabel(count, lang) {
  const ar = lang === "ar";
  if (!(count > 0)) return ar ? "تعليق" : "Comment";
  if (ar) return `تعليق، ${count === 1 ? "تعليق واحد" : `${count} تعليقات`}`;
  return `Comment, ${count} ${count === 1 ? "comment" : "comments"}`;
}

/** A Page post as Facebook draws it: header, text, picture, the counts line, the
 *  Like / Comment / Share action row (hovering Like raises the seven reactions),
 *  then the comments. */
export default function FbPostCard({ post, pageName, pageAvatar, lang, actions, onEdited, onDeleted, onOpenInsights }) {
  const ar = lang === "ar";
  const [liked, setLiked] = useState(false);
  const [commenting, setCommenting] = useState(false);
  const [draft, setDraft] = useState("");
  const [attachment, setAttachment] = useState("");
  const [attachmentOpen, setAttachmentOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(post.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState(false);
  const [steps, setSteps] = useState(0);
  const [sort, setSort] = useState("relevant");
  const [sortOpen, setSortOpen] = useState(false);
  const [strip, setStrip] = useState(false);
  const [kinds, setKinds] = useState(null);
  const kindsAsked = useRef(false);
  const stripTimer = useRef(null);
  // One pin action, matching the post's actual state (live defect: pin and
  // unpin were both offered). Local state flips only after the API confirms.
  const [pinned, setPinned] = useState(Boolean(post.isPinned ?? post.pinned));
  const menuRef = useRef(null);
  const commentRef = useRef(null);
  useEffect(() => {
    if (!menu && !sortOpen) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { setMenu(false); setSortOpen(false); } };
    const onDown = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) { setMenu(false); setSortOpen(false); } };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDown, true); };
  }, [menu, sortOpen]);
  useEffect(() => () => window.clearTimeout(stripTimer.current), []);
  const total = Math.max(post.commentsCount || 0, countAll(post.comments));
  const ordered = sortComments(post.comments, sort);
  const win = commentWindow(ordered, steps);

  const run = async (fn, after) => {
    setBusy(true);
    setError("");
    try { await fn(); after?.(); } catch (e) { setError(e?.message || (ar ? "تعذّر التنفيذ" : "That did not go through")); } finally { setBusy(false); }
  };
  const like = () => run(async () => { await actions.like(post.id, !liked); setLiked((v) => !v); });
  const showStrip = () => {
    window.clearTimeout(stripTimer.current);
    setStrip(true);
    if (kindsAsked.current) return;
    kindsAsked.current = true;
    fetchReactionBreakdown(post.id).then((r) => setKinds(r.kinds)).catch(() => { kindsAsked.current = false; });
  };
  const hideStripSoon = () => { stripTimer.current = window.setTimeout(() => setStrip(false), 250); };
  const attachmentUrl = attachment.trim();
  const attachmentBad = attachmentOpen && attachmentUrl !== "" && !/^https:\/\/\S+$/i.test(attachmentUrl);
  const sendComment = (event) => {
    event.preventDefault();
    const value = draft.trim();
    if ((!value && !attachmentUrl) || attachmentBad || busy) return;
    run(() => actions.comment(post.id, value, attachmentUrl || undefined), () => { setDraft(""); setAttachment(""); setAttachmentOpen(false); });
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
  const copyLink = () => {
    setMenu(false);
    if (navigator.clipboard?.writeText) run(() => navigator.clipboard.writeText(post.permalink));
  };
  const item = "fb-press flex w-full items-center gap-2 rounded-md px-3 py-2 text-start text-[15px] font-semibold hover:bg-[var(--fb-hover)]";
  const actionBtn = "fb-press flex flex-1 items-center justify-center gap-2 rounded-md py-1.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] disabled:cursor-not-allowed disabled:opacity-60";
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
            {pinned && <span className="font-semibold">{ar ? "· مثبّت" : "· Pinned"}</span>}
          </p>
        </div>
        <div className="relative" ref={menuRef}>
          <button type="button" onClick={() => setMenu((v) => !v)} aria-haspopup="menu" aria-expanded={menu} aria-label={ar ? "خيارات المنشور" : "Post options"} className="fb-press grid h-9 w-9 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]"><span className="text-[20px] leading-none">⋯</span></button>
          {menu && (
            <div role="menu" className="fb-pop absolute end-0 top-10 z-20 w-64 rounded-lg bg-white p-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
              <button role="menuitem" type="button" className={item} onClick={() => { setMenu(false); setEditing(true); setText(post.text); }}>{ar ? "تعديل المنشور" : "Edit post"}</button>
              {pinned
                ? <button role="menuitem" type="button" data-testid="fb-post-unpin" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostPinned(post.id, false), () => setPinned(false)); }}>{ar ? "إلغاء التثبيت" : "Unpin post"}</button>
                : <button role="menuitem" type="button" data-testid="fb-post-pin" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostPinned(post.id, true), () => setPinned(true)); }}>{ar ? "تثبيت المنشور" : "Pin post"}</button>}
              <button role="menuitem" type="button" data-testid="fb-post-hide" className={item} onClick={() => { setMenu(false); run(() => setFacebookPostHidden(post.id, true), onDeleted); }}>{ar ? "إخفاء المنشور" : "Hide post"}</button>
              {post.permalink && <a role="menuitem" href={post.permalink} target="_blank" rel="noreferrer noopener" className={item} onClick={() => setMenu(false)}>{ar ? "فتح على فيسبوك" : "Open on Facebook"}</a>}
              {post.permalink && <button role="menuitem" type="button" className={item} onClick={copyLink}>{ar ? "نسخ الرابط" : "Copy link"}</button>}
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
            <button type="button" onClick={() => setEditing(false)} className="fb-press rounded-md px-4 py-1.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)]">{ar ? "إلغاء" : "Cancel"}</button>
            <button type="submit" disabled={!text.trim() || busy} className="fb-press rounded-md px-4 py-1.5 text-[15px] font-semibold text-white disabled:bg-[var(--ms-divider)] disabled:text-[var(--fb-icon)]" style={{ background: text.trim() && !busy ? FB.blue : undefined }}>{ar ? "حفظ" : "Save"}</button>
          </div>
        </form>
      ) : post.text ? <p dir="auto" className="whitespace-pre-wrap break-words px-4 pb-3 pt-2 text-[15px] leading-[1.33]">{post.text}</p> : <div className="h-2" />}
      {post.picture && <img src={post.picture} alt="" loading="lazy" className="fb-fade-in max-h-[560px] w-full bg-[#f2f4f7] object-cover" />}
      <div data-testid="fb-engagement-row" className="mx-4 flex items-center gap-4 py-2.5 text-[15px]" style={{ color: FB.text2 }}>
        {reactionsShown > 0 && <FbReactionSummary objectId={post.id} total={reactionsShown} lang={lang} kinds={kinds || undefined} />}
        <span className="ms-auto flex items-center gap-3">
          {total > 0 && (
            <button type="button" data-testid="fb-comment-count" aria-label={commentActionLabel(total, lang)} onClick={() => { setCommenting(true); commentRef.current?.focus(); }} className="fb-press rounded-sm hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">
              {total} {ar ? (total === 1 ? "تعليق" : "تعليقات") : total === 1 ? "comment" : "comments"}
            </button>
          )}
          {(post.sharesCount || 0) > 0 && (
            <span data-testid="fb-share-count">{post.sharesCount} {ar ? (post.sharesCount === 1 ? "مشاركة" : "مشاركات") : post.sharesCount === 1 ? "share" : "shares"}</span>
          )}
        </span>
      </div>
      <div data-testid="fb-action-row" className="mx-4 flex items-center gap-1 border-y py-1" style={{ borderColor: FB.divider, color: FB.text2 }}>
        <span className="relative flex flex-1" onMouseEnter={showStrip} onMouseLeave={hideStripSoon}>
          {strip && (
            <span className="absolute bottom-full start-0 z-20 pb-1" onMouseEnter={showStrip} onMouseLeave={hideStripSoon}>
              <FbReactionStrip kinds={kinds} lang={lang} liked={liked} busy={busy} onLike={like} />
            </span>
          )}
          <button type="button" data-testid="fb-like-action" aria-label={ar ? "أعجبني" : "Like"} aria-pressed={liked} disabled={busy} onClick={like} onFocus={showStrip} onBlur={hideStripSoon} className={cn(actionBtn, liked && "text-[var(--fb-link)]")}>
            <FbLike filled={liked} size={20} />{ar ? "أعجبني" : "Like"}
          </button>
        </span>
        <button type="button" data-testid="fb-comment-action" aria-pressed={commenting} aria-label={commentActionLabel(total, lang)} onClick={() => { setCommenting((v) => !v); commentRef.current?.focus(); }} className={actionBtn}>
          <CommentIcon size={20} />{ar ? "تعليق" : "Comment"}
        </button>
      </div>
      {error && <p role="alert" className="px-4 pt-2 text-[13px]" style={{ color: FB.red }}>{error}</p>}
      <div className="space-y-3 px-4 py-3">
        {commentSortShown(post.comments, win.hidden) && (
          <div className="relative">
            <button type="button" data-testid="fb-comment-sort" aria-haspopup="menu" aria-expanded={sortOpen} onClick={() => setSortOpen((v) => !v)} className="fb-press inline-flex items-center gap-1 rounded-md px-1 py-0.5 text-[15px] font-semibold hover:bg-[var(--fb-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">
              {COMMENT_SORTS.find((x) => x.id === sort)[ar ? "ar" : "en"]}
              <span aria-hidden="true" className="text-[11px]">▾</span>
            </button>
            {sortOpen && (
              <div role="menu" className="fb-pop absolute start-0 top-8 z-20 w-56 rounded-lg bg-white p-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
                {COMMENT_SORTS.map((x) => (
                  <button key={x.id} role="menuitemradio" aria-checked={sort === x.id} type="button" onClick={() => { setSort(x.id); setSortOpen(false); setSteps(0); }} className={cn(item, sort === x.id && "bg-[var(--ms-selected)] text-[var(--fb-link)]")}>{x[ar ? "ar" : "en"]}</button>
                ))}
              </div>
            )}
          </div>
        )}
        {win.hidden > 0 && (
          <button type="button" onClick={() => setSteps((n) => n + 1)} className="fb-press block text-[15px] font-semibold hover:underline focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]" style={{ color: FB.text2 }}>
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
        <form onSubmit={sendComment}>
          <div className="flex items-center gap-2">
            <FbAvatar src={pageAvatar} name={pageName} size="h-8 w-8" />
            <div className="flex min-w-0 flex-1 items-center rounded-full px-3" style={{ background: FB.bubble }}>
              <input ref={commentRef} autoFocus={commenting} value={draft} onChange={(e) => setDraft(e.target.value)} disabled={busy} dir="auto" aria-label={ar ? "اكتب تعليقًا" : "Write a comment"} placeholder={ar ? `التعليق باسم ${pageName}...` : `Comment as ${pageName}...`} className="min-w-0 flex-1 bg-transparent py-2 text-[15px] outline-none placeholder:text-[var(--ms-secondary)]" />
              <button type="button" aria-pressed={attachmentOpen} onClick={() => setAttachmentOpen((v) => !v)} aria-label={ar ? "إرفاق صورة برابط" : "Attach a picture by link"} title={ar ? "إرفاق صورة برابط https" : "Attach a picture by https link"} className={cn("fb-press grid h-7 w-7 shrink-0 place-items-center rounded-full text-[15px] hover:bg-[var(--fb-hover)]", attachmentOpen ? "text-[var(--fb-link)]" : "text-[var(--ms-secondary)]")}>🖼</button>
              {commentSubmitShown(draft, attachmentUrl) && (
                <button type="submit" data-testid="fb-comment-submit" disabled={busy || attachmentBad} className="fb-press px-1 text-[14px] font-semibold text-[var(--fb-link)] disabled:text-[var(--fb-icon)]">{ar ? "نشر" : "Post"}</button>
              )}
            </div>
          </div>
          {attachmentOpen && (
            <div className="mt-1.5 ps-10">
              <input value={attachment} onChange={(e) => setAttachment(e.target.value)} dir="ltr" inputMode="url" placeholder="https://…" aria-label={ar ? "رابط الصورة المرفقة" : "Attached picture link"} aria-invalid={attachmentBad || undefined} className="w-full rounded-full border px-3 py-1.5 text-[13px] outline-none focus:border-[var(--fb-link)]" style={{ borderColor: attachmentBad ? FB.red : FB.border, background: FB.bg }} />
              {attachmentBad && <p role="alert" className="mt-1 text-[12px]" style={{ color: FB.red }}>{ar ? "الرابط يجب أن يبدأ بـ https" : "The link must start with https"}</p>}
            </div>
          )}
        </form>
      </div>
    </article>
  );
}
