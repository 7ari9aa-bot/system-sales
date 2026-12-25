import React, { useEffect, useRef } from "react";
import { CameraIcon, FileIcon, ImageIcon, ListIcon, MicIcon, PinIcon, StickerIcon, UserIcon } from "./icons";

const WORDS = {
  ar: { menu: "إرفاق", document: "مستند", media: "صور وفيديو", camera: "كاميرا", audio: "صوت", contact: "جهة اتصال", location: "الموقع", catalog: "الكتالوج", template: "قالب", sticker: "ملصق" },
  en: { menu: "Attach", document: "Document", media: "Photos & videos", camera: "Camera", audio: "Audio", contact: "Contact", location: "Location", catalog: "Catalog", template: "Template", sticker: "Sticker" },
};

const DOCUMENT_ACCEPT = ".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,application/pdf,text/plain";
const MEDIA_ACCEPT = "image/jpeg,image/png,image/webp,video/mp4,video/3gpp";
const AUDIO_ACCEPT = "audio/aac,audio/mp4,audio/mpeg,audio/amr,audio/ogg";

/**
 * The paperclip menu, in real WhatsApp's order and geometry (260px card,
 * radius 16, 48px rows, 36px coloured discs): document, photos, camera,
 * audio, contact, location, catalog, template, sticker. Poll and event sit
 * between contact and catalog in the app, but the Cloud API cannot send
 * either, so they are not imitated here. Each entry opens the browser's own
 * picker or a composer; a picked file goes to the preview, never straight
 * to the customer.
 */
export default function AttachMenu({ open, onClose, onPick, onOpenTemplates, onOpenInteractive, onOpenLocation, onOpenContact, lang = "ar" }) {
  const w = WORDS[lang] || WORDS.en;
  const ref = useRef(null);
  const docRef = useRef(null);
  const mediaRef = useRef(null);
  const cameraRef = useRef(null);
  const audioRef = useRef(null);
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
    e.target.value = "";
    if (file) onPick?.(file, { asSticker });
    onClose?.();
  };

  const item = "flex h-12 w-full items-center gap-3 px-4 text-[15px] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)] focus-visible:bg-[var(--wa-bg-hover)] focus-visible:outline-none";
  const disc = "grid h-9 w-9 shrink-0 place-items-center rounded-full text-white";
  return (
    <>
      <input ref={docRef} type="file" accept={DOCUMENT_ACCEPT} className="hidden" data-testid="attach-input-document" onChange={choose(false)} />
      <input ref={mediaRef} type="file" accept={MEDIA_ACCEPT} className="hidden" data-testid="attach-input-media" onChange={choose(false)} />
      <input ref={cameraRef} type="file" accept="image/*" capture="environment" className="hidden" data-testid="attach-input-camera" onChange={choose(false)} />
      <input ref={audioRef} type="file" accept={AUDIO_ACCEPT} className="hidden" data-testid="attach-input-audio" onChange={choose(false)} />
      <input ref={stickerRef} type="file" accept="image/webp" className="hidden" data-testid="attach-input-sticker" onChange={choose(true)} />
      {open && (
        <div ref={ref} role="menu" aria-label={w.menu} data-testid="attach-menu" dir={lang === "ar" ? "rtl" : "ltr"}
          className="absolute bottom-full start-2 z-30 mb-2 w-[260px] overflow-hidden rounded-2xl bg-[var(--wa-bg-panel)] py-2 shadow-[0_2px_12px_rgba(11,20,26,0.25)]">
          <button type="button" role="menuitem" className={item} data-testid="attach-document" onClick={() => docRef.current?.click()}>
            <span className={`${disc} bg-[var(--wa-attach-doc)]`}><FileIcon size={20} /></span>{w.document}
          </button>
          <button type="button" role="menuitem" className={item} data-testid="attach-media" onClick={() => mediaRef.current?.click()}>
            <span className={`${disc} bg-[#007bfc]`}><ImageIcon size={20} /></span>{w.media}
          </button>
          <button type="button" role="menuitem" className={item} data-testid="attach-camera" onClick={() => cameraRef.current?.click()}>
            <span className={`${disc} bg-[#ff2e74]`}><CameraIcon size={20} /></span>{w.camera}
          </button>
          <button type="button" role="menuitem" className={item} data-testid="attach-audio" onClick={() => audioRef.current?.click()}>
            <span className={`${disc} bg-[#ff7a00]`}><MicIcon size={20} /></span>{w.audio}
          </button>
          {onOpenContact && (
            <button type="button" role="menuitem" className={item} data-testid="attach-contact" onClick={() => { onClose?.(); onOpenContact(); }}>
              <span className={`${disc} bg-[#0795dc]`}><UserIcon size={20} /></span>{w.contact}
            </button>
          )}
          {onOpenLocation && (
            <button type="button" role="menuitem" className={item} data-testid="attach-location" onClick={() => { onClose?.(); onOpenLocation(); }}>
              <span className={`${disc} bg-[#1fa855]`}><PinIcon size={20} /></span>{w.location}
            </button>
          )}
          {onOpenInteractive && (
            <button type="button" role="menuitem" className={item} data-testid="attach-catalog" onClick={() => { onClose?.(); onOpenInteractive("catalog_message"); }}>
              <span className={`${disc} bg-[#0a7cff]`}><ListIcon size={20} /></span>{w.catalog}
            </button>
          )}
          {onOpenTemplates && (
            <button type="button" role="menuitem" className={item} data-testid="attach-template" onClick={() => { onClose?.(); onOpenTemplates(); }}>
              <span className={`${disc} bg-[var(--wa-green)]`}><ListIcon size={20} /></span>{w.template}
            </button>
          )}
          <button type="button" role="menuitem" className={item} data-testid="attach-sticker" onClick={() => stickerRef.current?.click()}>
            <span className={`${disc} bg-[#02a698]`}><StickerIcon size={20} /></span>{w.sticker}
          </button>
        </div>
      )}
    </>
  );
}
