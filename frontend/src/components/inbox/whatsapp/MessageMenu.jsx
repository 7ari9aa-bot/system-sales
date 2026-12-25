import React, { useEffect, useRef, useState } from "react";
import { CopyIcon, DownloadIcon, PlusIcon, ReplyIcon } from "./icons";
import { EMOJI_CATEGORIES, emojiMatchesSearch } from "../ChannelEmojiStickerPicker";
import { cn } from "@/lib/utils";

// The six quick reactions WhatsApp offers first.
export const QUICK_REACTIONS = ["👍", "❤️", "😂", "😮", "😢", "🙏"];

const WORDS = {
  ar: { reply: "رد", copy: "نسخ", download: "تنزيل", retry: "إعادة الإرسال", menu: "خيارات الرسالة", react: "تفاعل بـ", remove: "إزالة التفاعل", more: "المزيد من الرموز", search: "ابحث في الرموز…", none: "لا رموز مطابقة" },
  en: { reply: "Reply", copy: "Copy", download: "Download", retry: "Retry send", menu: "Message options", react: "React with", remove: "Remove reaction", more: "More emoji", search: "Search emoji…", none: "No matching emoji" },
};

/**
 * The menu that opens on a message: quick reactions on top, then Reply / Copy.
 * The "+" at the end of the reaction pill opens the full emoji picker, as in
 * WhatsApp — any single emoji can be the reaction, not only the six quick ones.
 * Pure of side effects: it reports a choice through callbacks and closes itself.
 * `mine` is the emoji we already reacted with; choosing it again withdraws it,
 * as in WhatsApp.
 */
export default function MessageMenu({ m, lang = "ar", mine = "", canReact = true, onReply, onCopy, onReact, onRetry, onDownload, onClose }) {
  const w = WORDS[lang] || WORDS.en;
  const ref = useRef(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState("");
  const hasText = Boolean((m.text || "").trim()) && !String(m.text).startsWith("blob:");

  useEffect(() => {
    const first = ref.current?.querySelector("button");
    first?.focus({ preventScroll: true });
    function onKey(e) {
      if (e.key === "Escape") { e.stopPropagation(); onClose?.(); return; }
      if (e.target?.tagName === "INPUT") return;
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const items = [...(ref.current?.querySelectorAll("button") || [])];
      if (!items.length) return;
      e.preventDefault();
      const at = items.indexOf(document.activeElement);
      const step = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : -1;
      items[(at + step + items.length) % items.length].focus({ preventScroll: true });
    }
    function onDown(e) { if (ref.current && !ref.current.contains(e.target)) onClose?.(); }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [onClose]);

  const done = (fn) => () => { fn?.(); onClose?.(); };

  return (
    <div ref={ref} role="menu" aria-label={w.menu} data-testid="message-menu" className="inbox-menu-in flex w-fit flex-col items-start gap-1.5">
      {canReact && (
        <div role="group" className="flex items-center gap-0.5 rounded-full bg-[var(--wa-bg-panel)] px-1.5 py-1 shadow-lg ring-1 ring-[var(--wa-divider)]">
          {QUICK_REACTIONS.map((emoji) => (
            <button
              key={emoji}
              type="button"
              role="menuitem"
              data-testid="quick-reaction"
              aria-label={mine === emoji ? `${w.remove} ${emoji}` : `${w.react} ${emoji}`}
              aria-pressed={mine === emoji}
              onClick={done(() => onReact?.(mine === emoji ? "" : emoji))}
              className={cn("grid h-9 w-9 place-items-center rounded-full text-[22px] leading-none transition-transform hover:scale-125 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]", mine === emoji && "bg-[var(--wa-reaction-selected)]")}
            >
              {emoji}
            </button>
          ))}
          <button
            type="button"
            data-testid="reaction-more"
            aria-label={w.more}
            title={w.more}
            aria-expanded={pickerOpen}
            onClick={() => setPickerOpen((v) => !v)}
            className="grid h-9 w-9 place-items-center rounded-full bg-[var(--wa-bg-hover)] text-[color:var(--wa-text-icon)] transition-transform hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]"
          >
            <PlusIcon size={18} />
          </button>
        </div>
      )}
      {canReact && pickerOpen && (
        <div data-testid="reaction-picker" className="w-[300px] max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl bg-[var(--wa-bg-panel)] shadow-lg ring-1 ring-[var(--wa-divider)]">
          <div className="border-b border-[color:var(--wa-divider)] p-2">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={w.search}
              aria-label={w.search}
              data-testid="reaction-search"
              className="h-9 w-full rounded-full bg-[var(--wa-bg-hover)] px-4 text-[13px] text-[color:var(--wa-text)] outline-none placeholder:text-[color:var(--wa-text-faint)]"
            />
          </div>
          <div className="max-h-[240px] overflow-y-auto scrollbar-thin p-2">
            {EMOJI_CATEGORIES.map((cat) => {
              const emojis = cat.emojis.filter((emoji) => emojiMatchesSearch(emoji, search));
              if (!emojis.length) return null;
              return (
                <div key={cat.id} className="grid grid-cols-8 gap-1">
                  {emojis.map((emoji) => (
                    <button
                      key={`${cat.id}-${emoji}`}
                      type="button"
                      data-testid="reaction-emoji"
                      aria-label={mine === emoji ? `${w.remove} ${emoji}` : `${w.react} ${emoji}`}
                      aria-pressed={mine === emoji}
                      onClick={done(() => onReact?.(mine === emoji ? "" : emoji))}
                      className={cn("grid h-8 w-8 place-items-center rounded-lg text-[20px] leading-none transition-transform hover:scale-125 hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]", mine === emoji && "bg-[var(--wa-reaction-selected)]")}
                    >
                      {emoji}
                    </button>
                  ))}
                </div>
              );
            })}
            {EMOJI_CATEGORIES.every((cat) => !cat.emojis.some((emoji) => emojiMatchesSearch(emoji, search))) && (
              <p className="py-4 text-center text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.none}</p>
            )}
          </div>
        </div>
      )}
      <div className="min-w-[220px] overflow-hidden rounded-xl bg-[var(--wa-bg-panel)] py-1.5 text-[14.5px] text-[color:var(--wa-text)] shadow-lg ring-1 ring-[var(--wa-divider)]">
        <button type="button" role="menuitem" data-testid="menu-reply" onClick={done(() => onReply?.(m))} className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
          <ReplyIcon size={18} />
          <span>{w.reply}</span>
        </button>
        {hasText && (
          <button type="button" role="menuitem" data-testid="menu-copy" onClick={done(() => onCopy?.(m))} className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
            <CopyIcon size={18} />
            <span>{w.copy}</span>
          </button>
        )}
        {onDownload && (
          <button type="button" role="menuitem" data-testid="menu-download" onClick={done(() => onDownload?.(m))} className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
            <DownloadIcon size={18} />
            <span>{w.download}</span>
          </button>
        )}
        {onRetry && m.status === "failed" && (
          <button type="button" role="menuitem" data-testid="menu-retry" onClick={done(() => onRetry?.(m))} className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
            <span aria-hidden="true" className="grid w-[18px] place-items-center">↻</span>
            <span>{w.retry}</span>
          </button>
        )}
      </div>
    </div>
  );
}
