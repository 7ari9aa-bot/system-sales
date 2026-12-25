import React, { useEffect, useRef } from "react";
import {
  FileText,
  Image as ImageIcon,
} from "lucide-react";
import { ACCEPT } from "@/components/inbox/channelAttachments";
import { WEBCHAT_ACCEPT } from "@/components/inbox/webchatAttachments";
import { cn } from "@/lib/utils";

export default function ChannelAttachmentMenu({
  isOpen,
  onClose,
  onFileSelected,
  lang = "ar",
  channelId: _channelId = "whatsapp",
}) {
  const fileInputRef = useRef(null);
  const docInputRef = useRef(null);
  const menuRef = useRef(null);

  // Escape and an outside press close it, like Instagram's menu (live defect:
  // Messenger's attachment menu only closed by toggling its button).
  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose?.(); } };
    const onDown = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) onClose?.(); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDown, true); };
  }, [isOpen, onClose]);

  if (!isOpen) return null;
  const isAr = lang === "ar";

  function handleFileInputChange(e, type) {
    const file = e.target.files?.[0];
    if (file) {
      onFileSelected(file, type);
      onClose();
    }
  }

  const items = [
    {
      id: "document",
      title: isAr ? "مستند" : "Document",
      color: "bg-[var(--wa-attach-doc)] hover:bg-[#7054f7]",
      icon: FileText,
      onClick: () => docInputRef.current?.click(),
    },
    {
      id: "media",
      title: isAr ? "الصور ومقاطع الفيديو" : "Photos & videos",
      color: "bg-[#007bfc] hover:bg-[#006ee0]",
      icon: ImageIcon,
      onClick: () => fileInputRef.current?.click(),
    },
  ];

  return (
    <>
      {/* Hidden File Inputs */}
      <input
        type="file"
        ref={fileInputRef}
        accept="image/*,video/*"
        className="hidden"
        onChange={(e) => handleFileInputChange(e, "image")}
      />
      <input
        type="file"
        ref={docInputRef}
        accept={_channelId === "webchat" ? WEBCHAT_ACCEPT : ACCEPT[_channelId] ?? ""}
        className="hidden"
        onChange={(e) => handleFileInputChange(e, "document")}
      />

      {/* Popover */}
      <div
        ref={menuRef}
        role="menu"
        data-testid="channel-attachment-menu"
        aria-label={isAr ? "خيارات المرفقات" : "Attachment options"}
        className={cn("absolute bottom-16 z-40", isAr ? "right-3 sm:right-6" : "left-3 sm:left-6", "p-2.5 rounded-2xl bg-white dark:bg-card border border-[var(--wa-bg-chip)] dark:border-border shadow-2xl flex flex-col gap-3 animate-in fade-in-50 slide-in-from-bottom-2 duration-150")}
      >
        <div className="flex flex-col gap-3 min-w-[190px]">
          {items.map((it) => {
            const Icon = it.icon;
            return (
              <button
                key={it.id}
                type="button"
                onClick={it.onClick}
                className="flex items-center gap-3 p-1.5 rounded-xl hover:bg-[var(--wa-bg-hover)] dark:hover:bg-surface text-start transition-colors group"
              >
                <span className={cn("h-10 w-10 rounded-full text-white grid place-items-center shrink-0 shadow-sm transition-transform group-hover:scale-105", it.color)}>
                  <Icon className="h-5 w-5" />
                </span>
                <span className="text-[13px] font-medium text-[var(--wa-text)] dark:text-foreground">
                  {it.title}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </>
  );
}
