import React, { useEffect, useRef } from "react";
import { CameraIcon, ClockIcon, FileIcon, ListIcon, PinIcon, UserIcon } from "./icons";

const WORDS = {
  ar: { menu: "إرفاق", document: "مستند", media: "صور وفيديو", sticker: "ملصق", camera: "كاميرا", template: "قالب", interactive: "رسالة تفاعلية", location: "الموقع", contact: "جهة اتصال" },
  en: { menu: "Attach", document: "Document", media: "Photos & videos", sticker: "Sticker", camera: "Camera", template: "Template", interactive: "Interactive message", location: "Location", contact: "Contact" },
};

const DOCUMENT_ACCEPT = ".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,application/pdf,text/plain";
const MEDIA_ACCEPT = "image/jpeg,image/png,image/webp,video/mp4,video/3gpp";

/**
 * The "+" menu: the kinds of file WhatsApp lets an agent send. Each entry opens
 * the browser's own file picker; the picked file goes to the preview, never
 * straight to the customer.
 */
export default function AttachMenu({ open, onClose, onPick, onOpenTemplates, onOpenInteractive, onOpenLocation, onOpenContact, lang = "ar" }) {
  const w = WORDS[lang] || WORDS.en;
  const ref = useRef(null);
  const docRef = useRef(null);
  const mediaRef = useRef(null);
  const stickerRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") onClose?.(); };
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) onClose?.(); };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [open, onClose]);

  const choose = (asSticker) => (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // picking the same file twice must still fire
    if (file) onPick?.(file, { asSticker });
    onClose?.();
  };

  const item = "flex h-10 w-full items-center gap-3 px-3 text-[14.5px] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none";
  return (
    <>
      <input ref={docRef} type="file" accept={DOCUMENT_ACCEPT} className="hidden" data-testid="attach-input-document" onChange={choose(false)} />
      <input ref={mediaRef} type="file" accept={MEDIA_ACCEPT} className="hidden" data-testid="attach-input-media" onChange={choose(false)} />
      <input ref={stickerRef} type="file" accept="image/webp" className="hidden" data-testid="attach-input-sticker" onChange={choose(true)} />
      {open && (
        <div ref={ref} role="menu" aria-label={w.menu} data-testid="attach-menu" dir={lang === "ar" ? "rtl" : "ltr"}
          className="inbox-menu-in absolute bottom-full left-0 z-30 mb-2 w-[240px] max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl bg-[var(--wa-bg-panel)] py-2 shadow-[0_2px_12px_rgba(11,20,26,0.25)]">
          <button type="button" role="menuitem" className={item} data-testid="attach-document" onClick={() => docRef.current?.click()}>
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-doc)] text-white"><FileIcon size={20} /></span>{w.document}
          </button>
          <button type="button" role="menuitem" className={item} data-testid="attach-media" onClick={() => mediaRef.current?.click()}>
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-media)] text-white"><CameraIcon size={20} /></span>{w.media}
          </button>
          <button type="button" role="menuitem" className={item} data-testid="attach-sticker" onClick={() => stickerRef.current?.click()}>
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-sticker)] text-lg text-white" aria-hidden="true">☺</span>{w.sticker}
          </button>
          {onOpenContact && (
            <button type="button" role="menuitem" className={item} data-testid="attach-contact" onClick={() => { onClose?.(); onOpenContact(); }}>
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-contact)] text-white"><UserIcon size={20} /></span>{w.contact}
            </button>
          )}
          {onOpenLocation && (
            <button type="button" role="menuitem" className={item} data-testid="attach-location" onClick={() => { onClose?.(); onOpenLocation(); }}>
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-location)] text-white"><PinIcon size={20} /></span>{w.location}
            </button>
          )}
          {onOpenInteractive && (
            <button type="button" role="menuitem" className={item} data-testid="attach-interactive" onClick={() => { onClose?.(); onOpenInteractive(); }}>
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-attach-interactive)] text-white"><ListIcon size={20} /></span>{w.interactive}
            </button>
          )}
          {onOpenTemplates && (
            <button type="button" role="menuitem" className={item} data-testid="attach-template" onClick={() => { onClose?.(); onOpenTemplates(); }}>
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--wa-green)] text-white"><ClockIcon size={20} /></span>{w.template}
            </button>
          )}
        </div>
      )}
    </>
  );
}
