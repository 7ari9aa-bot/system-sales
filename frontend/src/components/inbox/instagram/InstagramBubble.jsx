import React, { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { IgHeart, IgReply } from "@/components/instagram/igIcons";
import { instagramKind } from "./messageKind";
import { AudioBody, CardBody, DeletedBody, FileBody, HeartBody, ImageBody, StickerBody, UnsupportedBody, VideoBody } from "./InstagramBodies";
import { safeMediaUrl } from "@/lib/safeMediaUrl";
import { contextMenuPosition } from "../whatsapp/contextMenuPosition";

const SEEN = { en: "Seen", ar: "تمت المشاهدة" };
const SENT = { en: "Sent", ar: "تم الإرسال" };
// Instagram's outgoing bubble is its gradient, not a flat blue (live defect).
export const IG_OUT_GRADIENT = "linear-gradient(135deg,#4a5df9 0%,#9333ea 55%,#d62976 100%)";
// Instagram's Send API lets a business react with the heart only.
const HEART = "\u2764\ufe0f";

// Instagram draws an outgoing "Seen" once, under the newest message we sent, never a tick on each.
export function InstagramBubble({ m, th, lang = "ar", showSeen = false, showSent = false, onOpenImage, onReact, onReply, onCopy, group = null, peerName = "", peerAvatarUrl = "", peerInitials = "" }) {
  const out = m.side === "out";
  const kind = instagramKind(m);
  const bare = kind === "heart" || kind === "sticker"; // these float with no bubble around them
  const radius = th?.bubbleRadius ?? 18;
  // A run of bubbles from one person sits 2px apart; the last one carries Instagram's small tail.
  const grouped = Boolean(group) && !group.alone;
  const tail = grouped && group.last;
  const text = String(m.text || "").trim();
  const caption = kind === "text" || kind === "deleted" || kind === "unsupported" || kind === "heart" || kind === "sticker" ? "" : text;

  // F22: a stored media URL is sender-controlled — only https: (the app's
  // own signed URLs) and blob: (local upload previews) may be rendered.
  // An unsafe URL renders the "unsupported" body, never an <img>/<video>.
  // File links stay on the existing https-only safeHttps guard (FileBody).
  const mediaSrc = safeMediaUrl(m.mediaUrl);
  const mediaBody = (kind === "sticker" || kind === "image" || kind === "video" || kind === "voice") && !mediaSrc
    ? <UnsupportedBody lang={lang} />
    : null;

  let body;
  if (kind === "deleted") body = <DeletedBody lang={lang} />;
  else if (kind === "unsupported" || mediaBody) body = mediaBody || <UnsupportedBody lang={lang} />;
  else if (kind === "heart") body = <HeartBody />;
  else if (kind === "sticker") body = <StickerBody src={mediaSrc} />;
  else if (kind === "image") body = <ImageBody src={mediaSrc} lang={lang} onOpen={onOpenImage && (() => onOpenImage(m.id))} />;
  else if (kind === "video") body = <VideoBody src={mediaSrc} lang={lang} />;
  else if (kind === "voice") body = <AudioBody src={mediaSrc} lang={lang} />;
  else if (kind === "file") body = <FileBody src={m.mediaUrl} label={m.fileName} lang={lang} />;
  else if (kind === "share" || kind === "story_reply" || kind === "story_mention") {
    const preview = mediaSrc && /\.(jpe?g|png|webp|gif)(\?|$)/i.test(mediaSrc) ? <img src={mediaSrc} alt="" loading="lazy" className="h-full w-full object-cover" /> : null;
    body = <CardBody card={m.card} kind={kind} lang={lang} preview={preview} />;
  } else body = <span dir="auto" className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{text}</span>;

  // Instagram quotes the message you answer inside the new bubble: the sender's name, then one
  // line of the original. The heart and a sticker have no bubble to sit in, so they keep a pill.
  const quoteName = m.replyTo
    ? m.replyTo.direction === "outbound"
      ? (lang === "ar" ? "أنت" : "You")
      : (peerName || (lang === "ar" ? "العميل" : "Customer"))
    : "";
  const quoteBody = m.replyTo
    ? m.replyTo.available === false
      ? (lang === "ar" ? "الرسالة غير متاحة" : "Message unavailable")
      : m.replyTo.body || m.replyTo.text || "…"
    : "";
  const inlineQuote = Boolean(m.replyTo) && !bare && kind !== "image" && kind !== "video";
  const quoteBlock = m.replyTo ? (
    <div
      data-testid="ig-quote"
      dir="auto"
      className="mb-1.5 pe-1"
      style={{ borderInlineStartWidth: 2, borderInlineStartStyle: "solid", borderInlineStartColor: out ? "rgba(255,255,255,0.55)" : "rgba(12,16,20,0.25)", paddingInlineStart: 8 }}
    >
      <div className={cn("truncate text-[12px] font-semibold", out ? "text-white/90" : "text-[var(--ig-secondary)]")}>{quoteName}</div>
      <div className={cn("truncate text-[13px] leading-4", out ? "text-white/80" : "text-[var(--ig-secondary)]")}>{quoteBody}</div>
    </div>
  ) : null;

  const reactions = Array.isArray(m.reactions) ? m.reactions.filter(Boolean) : [];
  const liked = m.myReaction === HEART;
  const canHeart = Boolean(onReact) && !out && !bare && kind !== "deleted" && kind !== "unsupported";
  // Instagram reacts to a double click (double tap on a phone) with the heart, the one reaction its
  // Send API can post. A second double click takes it back, the way a double tap toggles a like.
  const onDoubleClick = canHeart ? () => onReact(liked ? "" : HEART) : undefined;
  // Instagram lets you quote any message, yours or theirs (Send API `reply_to`), so the
  // affordance sits on both sides and on every kind except the bare heart/sticker.
  const canReply = Boolean(onReply) && !bare && kind !== "deleted";
  const canCopy = Boolean(text) && kind !== "deleted";
  const menuItems = [
    ...(canHeart ? [{ id: "heart", label: liked ? (lang === "ar" ? "إزالة القلب" : "Remove heart") : (lang === "ar" ? "تفاعل بقلب" : "React with a heart"), glyph: HEART, onClick: () => onReact(liked ? "" : HEART) }] : []),
    ...(canReply ? [{ id: "reply", label: lang === "ar" ? "رد" : "Reply", glyph: null, onClick: () => onReply(m) }] : []),
    ...(canCopy ? [{ id: "copy", label: lang === "ar" ? "نسخ" : "Copy", glyph: "⧉", onClick: () => (onCopy || ((value) => navigator.clipboard?.writeText(value)))(text) }] : []),
  ];
  const showAvatar = !out && (!group || group.last || group.alone);
  return (
    <div className={cn("inbox-msg-in flex flex-col", out ? "items-end" : "items-start", group && !group.first ? "mt-0.5" : "mt-3")}>
      {m.replyTo && !inlineQuote && (
        <div data-testid="ig-quote" className="mb-0.5 max-w-[76%] truncate rounded-xl bg-black/5 px-3 py-1 text-[12px] text-[var(--ig-secondary)]" dir="auto">
          {quoteBody}
        </div>
      )}
      <IgMenuShell lang={lang} items={menuItems}>
      <div className={cn("group relative flex max-w-[82%] items-end gap-1.5 sm:max-w-[76%]", reactions.length && "mb-3")}>
        {!out && (
          <span data-testid="ig-peer-avatar" aria-hidden="true" className="grid h-6 w-6 shrink-0 place-items-center overflow-hidden rounded-full bg-[var(--ig-fill)] text-[9px] font-semibold text-[var(--ig-secondary)]">
            {showAvatar && peerAvatarUrl ? <img src={peerAvatarUrl} alt="" className="h-full w-full object-cover" /> : showAvatar ? (peerInitials || "") : ""}
          </span>
        )}
        <div
          data-testid="ig-bubble"
          className={cn("text-[15px] leading-5", bare ? "" : "px-3 py-2", kind === "image" || kind === "video" ? "overflow-hidden !p-1" : "")}
          title={m.time || undefined}
          onDoubleClick={onDoubleClick}
          style={bare ? undefined : { background: out ? IG_OUT_GRADIENT : th?.in || "var(--ig-hover)", color: out ? th?.outText || "#fff" : th?.inText || "var(--ig-text)", borderRadius: radius, ...(tail ? (out ? { borderBottomRightRadius: 6 } : { borderBottomLeftRadius: 6 }) : {}) }}
        >
          {inlineQuote && quoteBlock}
          {body}
          {caption && <div dir="auto" className="mt-1.5 whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{caption}</div>}
        </div>
        {!bare && m.time && (
          <span data-testid="ig-time" dir="ltr" className="shrink-0 select-none text-[10.5px] text-[var(--ig-faint)] opacity-0 transition-opacity duration-150 group-hover:opacity-100">{m.time}</span>
        )}
        {canReply && (
          <button type="button" data-testid="ig-reply" aria-label={lang === "ar" ? "الرد على الرسالة" : "Reply to message"}
            onClick={() => onReply(m)}
            className="inbox-press shrink-0 rounded-full p-1 text-[var(--ig-secondary)] opacity-0 hover:bg-[var(--ig-hover)] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ig-accent)] group-hover:opacity-100">
            <IgReply size={16} />
          </button>
        )}
        {canHeart && (
          <button type="button" data-testid="ig-react-heart" aria-pressed={liked} aria-label={liked ? (lang === "ar" ? "إزالة القلب" : "Remove heart") : (lang === "ar" ? "أرسل قلبًا" : "React with a heart")}
            onClick={() => onReact(liked ? "" : HEART)}
            className={cn("shrink-0 rounded-full p-1 text-[var(--ig-secondary)] hover:bg-[var(--ig-hover)] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ig-accent)] group-hover:opacity-100", liked ? "opacity-100 text-[var(--ig-red)]" : "opacity-0")}>
            <IgHeart size={16} filled={liked} />
          </button>
        )}
        {reactions.length > 0 && (
          <span data-testid="ig-reactions" className={cn("absolute -bottom-3 flex items-center rounded-full border border-[var(--ig-border)] bg-white px-1.5 text-[13px] leading-5 shadow-sm", out ? "end-2" : "start-2")}>
            {reactions.join("")}
          </span>
        )}
      </div>
      </IgMenuShell>
      {Array.isArray(m.quickReplies) && m.quickReplies.length > 0 && (
        <div data-testid="ig-quick-sent" className={cn("mt-1 flex max-w-[82%] flex-wrap gap-1.5 sm:max-w-[76%]", out ? "justify-end" : "justify-start")}>
          {m.quickReplies.map((title) => <span key={title} dir="auto" className="rounded-full border border-[var(--ig-border)] px-3 py-1 text-[13px] font-semibold text-[var(--ig-out)]">{title}</span>)}
        </div>
      )}
      {showSeen && out
        ? <span data-testid="ig-seen" className="mt-0.5 px-1 pe-[72px] text-[11px] text-[var(--ig-secondary)]">{SEEN[lang === "ar" ? "ar" : "en"]}</span>
        : showSent && out && <span data-testid="ig-sent" className="mt-0.5 px-1 pe-[72px] text-[11px] text-[var(--ig-secondary)]">{SENT[lang === "ar" ? "ar" : "en"]}</span>}
    </div>
  );
}

// Right-click menu at the cursor, real actions only (heart / reply / copy).
// Kept as a child so InstagramBubble itself stays hook-free.
function IgMenuShell({ lang, items, children }) {
  const [point, setPoint] = useState(null);
  const ref = useRef(null);
  const [pos, setPos] = useState(null);
  useEffect(() => {
    if (!point || !ref.current) { setPos(null); return; }
    const r = ref.current.getBoundingClientRect();
    setPos(contextMenuPosition({ x: point.x, y: point.y, width: r.width, height: r.height, viewportWidth: window.innerWidth, viewportHeight: window.innerHeight }));
  }, [point]);
  useEffect(() => {
    if (!point) return undefined;
    const close = (e) => { if (e.type === "keydown" && e.key !== "Escape") return; if (e.type === "mousedown" && ref.current?.contains(e.target)) return; setPoint(null); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [point]);
  return (
    <div className="contents" onContextMenu={items.length ? (e) => { e.preventDefault(); setPoint({ x: e.clientX, y: e.clientY }); } : undefined}>
      {children}
      {point && (
        <div ref={ref} role="menu" aria-label={lang === "ar" ? "خيارات الرسالة" : "Message options"} data-testid="ig-message-menu"
          className="inbox-menu-in fixed z-50 min-w-[200px] overflow-hidden rounded-xl bg-white py-1.5 text-[14px] text-[var(--ig-ink)] shadow-xl ring-1 ring-[var(--ig-border)]"
          style={pos ? { left: pos.left, top: pos.top } : { left: point.x, top: point.y, visibility: "hidden" }}>
          {items.map((item) => (
            <button key={item.id} type="button" role="menuitem" data-testid={`ig-menu-${item.id}`}
              className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--ig-hover)]"
              onClick={() => { item.onClick(); setPoint(null); }}>
              {item.id === "reply" ? <IgReply size={16} /> : <span aria-hidden="true" className="grid w-4 place-items-center">{item.glyph}</span>}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
