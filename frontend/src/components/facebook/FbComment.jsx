import React, { useEffect, useRef, useState } from "react";
import FbAvatar from "@/components/facebook/FbAvatar";
import { FB } from "@/components/facebook/fbTheme";
import { editFacebookComment, mentionHandle, replyMention } from "@/lib/facebookApi";
import { cn } from "@/lib/utils";

// Meta allows one private reply per comment, within 7 days of it (can_reply_privately).
const PRIVATE_REPLY_DAYS = 7;
export const canPrivateReply = (comment, now = Date.now()) => {
  const at = new Date(comment.commentedAt || 0).getTime();
  return Number.isFinite(at) && at > 0 && now - at <= PRIVATE_REPLY_DAYS * 86400000;
};

/** Which actions a comment offers. Reply is open on the Page's own comment as well, as on Facebook;
 *  Like is open on it too (Facebook's own page lets the Page like its comment; Meta's Likes edge only
 *  requires that the Page "be able to like the object"). Editing is the Page's own comment only —
 *  Meta lets an app edit a comment it wrote, nobody else's. Hiding and a private message only make
 *  sense for someone else's comment. */
export function commentActions(comment, depth = 0) {
  const own = !!comment.isPage;
  const hidden = !!comment.hidden;
  return {
    like: true,
    reply: !hidden && depth === 0,
    edit: own && !hidden,
    hide: !own,
    privateReply: !own && !hidden,
  };
}

/** Whether the Like button is pressed. Meta's answer (`pageLiked`) rules until the person presses the
 *  button on this screen (`pressed` is then true or false); a state frozen at mount would miss an answer
 *  that arrives after the first draw, when the sync updates the row. */
export function likedNow(comment, pressed) {
  return pressed === null || pressed === undefined ? !!comment.pageLiked : !!pressed;
}

/** The like count to draw. Meta's count already includes a like the Page gave earlier (`pageLiked`), so
 *  only a change made on this screen moves it: +1 for a new like, -1 for taking back a stored one. */
export function shownLikeCount(comment, liked) {
  const stored = comment.likes || 0;
  const was = !!comment.pageLiked;
  return Math.max(0, stored + (liked && !was ? 1 : 0) - (!liked && was ? 1 : 0));
}

/** What sits on a comment's name line, in order: the name, the Author badge on a Page's own comment,
 *  then the age. Facebook keeps the age up there beside the name, not under the bubble. */
export function commentHeader(comment, lang) {
  const ar = lang === "ar";
  const parts = [{ kind: "author", text: comment.author }];
  if (comment.isPage) parts.push({ kind: "badge", text: ar ? "كاتب المنشور" : "Author" });
  if (comment.timeLabel) parts.push({ kind: "time", text: comment.timeLabel });
  return parts;
}

/** The picture a comment carries, when the server sent one (`attachment_url`). */
export const commentAttachment = (comment) => comment.attachmentUrl || comment.attachment_url || "";

/** One comment like Facebook draws it: grey bubble with name, badge and age, a ⋯ menu that
 *  appears on hover beside the bubble (edit / hide / private message / delete live there, as on
 *  Facebook), then Like · Reply under it. Every action goes to Facebook first. */
export default function FbComment({ comment, postId, pageName, pageAvatar, lang, actions, depth = 0 }) {
  const ar = lang === "ar";
  const [replying, setReplying] = useState(false);
  const [privateOpen, setPrivateOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [attachment, setAttachment] = useState("");
  const [attachmentOpen, setAttachmentOpen] = useState(false);
  const [pressed, setPressed] = useState(null);
  const liked = likedNow(comment, pressed);
  const [tagged, setTagged] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState(comment.text || "");
  const [editedText, setEditedText] = useState(null);
  const menuRef = useRef(null);
  useEffect(() => {
    if (!menu) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setMenu(false); };
    const onDown = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenu(false); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDown, true); };
  }, [menu]);

  const run = async (fn, after) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      after?.();
    } catch (e) {
      setError(e?.message || (ar ? "تعذّر التنفيذ" : "That did not go through"));
    } finally {
      setBusy(false);
    }
  };
  const attachmentUrl = attachment.trim();
  const attachmentBad = attachmentOpen && attachmentUrl !== "" && !/^https:\/\/\S+$/i.test(attachmentUrl);
  const submit = (event) => {
    event.preventDefault();
    const text = draft.trim();
    if (busy || attachmentBad || (!text && !attachmentUrl)) return;
    // Facebook opens a reply with the person's name already in it; a public reply tags them unless
    // the owner removed the name. A private reply goes to one person's inbox, so it tags nobody and
    // carries no attachment (Meta's private-reply edge takes text only).
    const send = privateOpen
      ? actions.sendPrivate(comment.id, postId, text)
      : actions.reply(comment.id, postId, text, replyMention(comment, { tagged, privateReply: privateOpen }), attachmentUrl || undefined);
    run(() => send, () => { setDraft(""); setAttachment(""); setAttachmentOpen(false); setReplying(false); setPrivateOpen(false); setTagged(true); });
  };
  const saveEdit = (event) => {
    event.preventDefault();
    const text = editText.trim();
    if (!text || busy) return;
    const edit = actions.editComment ? () => actions.editComment(comment.id, postId, text) : () => editFacebookComment(comment.id, text);
    run(edit, () => { setEditedText(text); setEditing(false); });
  };
  const toggleLike = () => run(async () => { await actions.like(comment.id, !liked); setPressed(!liked); });
  const link = "fb-press font-semibold hover:underline focus-visible:rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] disabled:opacity-50";
  const item = "fb-press flex w-full items-center gap-2 rounded-md px-3 py-2 text-start text-[15px] font-semibold hover:bg-[var(--fb-hover)] disabled:opacity-50";
  const shownLikes = shownLikeCount(comment, liked);
  const actions_ = commentActions(comment, depth);
  const shownText = editedText ?? comment.text;
  const picture = commentAttachment(comment);
  const canPrivate = actions_.privateReply && !comment.privateRepliedAt && canPrivateReply(comment);
  return (
    <div data-testid={`fb-comment-${comment.id}`} className={cn("fb-comment min-w-0", comment.hidden && "opacity-60")}>
      <div className="flex items-start gap-2">
        <FbAvatar src={comment.isPage ? pageAvatar : ""} name={comment.author} size={depth ? "h-7 w-7" : "h-8 w-8"} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1">
            <div className="relative inline-block max-w-full rounded-[18px] px-3 py-2 text-[15px] leading-[1.35]" style={{ background: FB.bubble }}>
              <span className="flex flex-wrap items-baseline gap-x-1.5">
                {commentHeader(comment, lang).map((part) => (
                  part.kind === "author" ? <span key="author" className="text-[13px] font-semibold">{part.text}</span>
                    : part.kind === "badge" ? <span key="badge" className="text-[12px] font-normal" style={{ color: FB.text2 }}>{part.text}</span>
                      : <time key="time" className="text-[12px] font-normal" style={{ color: FB.text2 }}>{part.text}</time>
                ))}
                {editedText != null && <span className="text-[12px] font-normal" style={{ color: FB.text2 }}>{ar ? "تم التعديل" : "Edited"}</span>}
              </span>
              {editing ? (
                <form onSubmit={saveEdit} className="mt-1">
                  <textarea autoFocus value={editText} onChange={(e) => setEditText(e.target.value)} rows={2} dir="auto" aria-label={ar ? "تعديل التعليق" : "Edit comment"} className="w-full min-w-[220px] resize-none rounded-lg border bg-white p-2 text-[15px] outline-none focus:border-[var(--fb-link)]" style={{ borderColor: FB.border }} />
                  <span className="mt-1 flex justify-end gap-1">
                    <button type="button" onClick={() => setEditing(false)} className="fb-press rounded-md px-3 py-1 text-[13px] font-semibold hover:bg-[var(--fb-hover)]">{ar ? "إلغاء" : "Cancel"}</button>
                    <button type="submit" disabled={!editText.trim() || busy} className="fb-press rounded-md px-3 py-1 text-[13px] font-semibold text-white disabled:bg-[var(--ms-divider)] disabled:text-[var(--fb-icon)]" style={{ background: editText.trim() && !busy ? FB.blue : undefined }}>{ar ? "حفظ" : "Save"}</button>
                  </span>
                </form>
              ) : shownText ? <p dir="auto" className="whitespace-pre-wrap break-words">{shownText}</p> : null}
              {picture && (
                <a href={picture} target="_blank" rel="noreferrer noopener" className="mt-1 block">
                  <img src={picture} alt={ar ? "صورة مرفقة بالتعليق" : "Picture attached to the comment"} loading="lazy" className="fb-fade-in max-h-[220px] max-w-full rounded-lg object-cover" />
                </a>
              )}
            </div>
            <div className="relative shrink-0" ref={menuRef}>
              <button type="button" data-testid="fb-comment-menu" onClick={() => setMenu((v) => !v)} aria-haspopup="menu" aria-expanded={menu} aria-label={ar ? "خيارات التعليق" : "Comment options"} className="fb-comment-tools fb-press grid h-7 w-7 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]"><span className="text-[16px] leading-none">⋯</span></button>
              {menu && (
                <div role="menu" className="fb-pop absolute start-0 top-8 z-20 w-60 rounded-lg bg-white p-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
                  {actions_.edit && (
                    <button role="menuitem" type="button" data-testid="fb-comment-edit" className={item} onClick={() => { setMenu(false); setEditText(shownText || ""); setEditing(true); }}>{ar ? "تعديل التعليق" : "Edit comment"}</button>
                  )}
                  {actions_.hide && (
                    <button role="menuitem" type="button" disabled={busy} className={item} onClick={() => { setMenu(false); run(() => actions.hide(comment.id, postId, !comment.hidden)); }}>{comment.hidden ? (ar ? "إظهار التعليق" : "Unhide comment") : (ar ? "إخفاء التعليق" : "Hide comment")}</button>
                  )}
                  {canPrivate && (
                    <button role="menuitem" type="button" className={item} onClick={() => { setMenu(false); setPrivateOpen(true); setReplying(true); }}>{ar ? "رد خاص في ماسنجر" : "Message privately"}</button>
                  )}
                  <button role="menuitem" type="button" disabled={busy} className={cn(item, "text-[var(--ms-danger)]")} onClick={() => { setMenu(false); if (window.confirm(ar ? "حذف هذا التعليق نهائيًا؟" : "Delete this comment for good?")) run(() => actions.removeComment(comment.id, postId)); }}>{ar ? "حذف التعليق" : "Delete comment"}</button>
                </div>
              )}
            </div>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 px-3 text-[12px]" style={{ color: FB.text2 }}>
            {actions_.like && <button type="button" aria-pressed={liked} disabled={busy} onClick={toggleLike} className={cn(link, liked && "text-[var(--fb-link)]")}>{liked ? (ar ? "إزالة أعجبني" : "Remove like") : (ar ? "أعجبني" : "Like")}</button>}
            {actions_.reply && <button type="button" onClick={() => { setReplying((v) => !v); setPrivateOpen(false); setTagged(true); }} className={link}>{ar ? "رد" : "Reply"}</button>}
            <span data-testid="comment-like-count" className="inline-flex items-center gap-1 font-normal" title={ar ? "الإعجابات" : "Likes"}><span className="grid h-4 w-4 place-items-center rounded-full text-[9px] text-white" style={{ background: FB.blue }} aria-hidden="true">👍</span>{shownLikes}</span>
            {comment.hidden && <span className="font-normal">{ar ? "مخفي" : "Hidden"}</span>}
          </div>
          {error && <p role="alert" className="mt-1 px-3 text-[12px]" style={{ color: FB.red }}>{error}</p>}
        </div>
      </div>
      {(comment.replies || []).length > 0 && (
        <div className="mt-2 space-y-2 ps-10">
          {comment.replies.map((r) => <FbComment key={r.id} comment={r} postId={postId} pageName={pageName} pageAvatar={pageAvatar} lang={lang} actions={actions} depth={1} />)}
        </div>
      )}
      {replying && (
        <form onSubmit={submit} className="mt-2 ps-10">
          <div className="flex items-center gap-2">
            <FbAvatar src={pageAvatar} name={pageName} size="h-7 w-7" />
            <div className="flex min-w-0 flex-1 items-center gap-1 rounded-full px-3" style={{ background: FB.bubble }}>
              {!privateOpen && tagged && mentionHandle(comment) && (
                <span data-testid="fb-mention-chip" className="inline-flex shrink-0 items-center gap-1 rounded-md bg-[var(--ms-selected)] px-1.5 py-0.5 text-[14px] font-medium text-[var(--fb-link)]">
                  {mentionHandle(comment).label}
                  <button type="button" onClick={() => setTagged(false)} aria-label={ar ? "إزالة الإشارة" : "Remove mention"} className="leading-none hover:text-[#0b57d0]">×</button>
                </span>
              )}
              <input autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} dir="auto" disabled={busy} aria-label={privateOpen ? (ar ? "رد خاص" : "Private reply") : (ar ? "رد" : "Reply")} placeholder={privateOpen ? (ar ? "رسالة خاصة للمعلّق في ماسنجر..." : "Private message in Messenger...") : (ar ? `الرد باسم ${pageName}...` : `Reply as ${pageName}...`)} className="min-w-0 flex-1 bg-transparent py-2 text-[15px] outline-none placeholder:text-[var(--ms-secondary)]" />
              {!privateOpen && (
                <button type="button" aria-pressed={attachmentOpen} onClick={() => setAttachmentOpen((v) => !v)} aria-label={ar ? "إرفاق صورة برابط" : "Attach a picture by link"} title={ar ? "إرفاق صورة برابط https" : "Attach a picture by https link"} className={cn("fb-press grid h-7 w-7 shrink-0 place-items-center rounded-full text-[15px] hover:bg-[var(--fb-hover)]", attachmentOpen ? "text-[var(--fb-link)]" : "text-[var(--ms-secondary)]")}>🖼</button>
              )}
              <button type="submit" disabled={(!draft.trim() && !attachmentUrl) || attachmentBad || busy} aria-label={ar ? "إرسال" : "Send"} className="fb-press px-1 text-[14px] font-semibold text-[var(--fb-link)] disabled:text-[var(--fb-icon)]">{ar ? "إرسال" : "Send"}</button>
            </div>
          </div>
          {attachmentOpen && !privateOpen && (
            <div className="mt-1.5 ps-9">
              <input value={attachment} onChange={(e) => setAttachment(e.target.value)} dir="ltr" inputMode="url" placeholder="https://…" aria-label={ar ? "رابط الصورة المرفقة" : "Attached picture link"} aria-invalid={attachmentBad || undefined} className="w-full rounded-full border px-3 py-1.5 text-[13px] outline-none focus:border-[var(--fb-link)]" style={{ borderColor: attachmentBad ? FB.red : FB.border, background: FB.bg }} />
              {attachmentBad && <p role="alert" className="mt-1 text-[12px]" style={{ color: FB.red }}>{ar ? "الرابط يجب أن يبدأ بـ https" : "The link must start with https"}</p>}
            </div>
          )}
        </form>
      )}
    </div>
  );
}
