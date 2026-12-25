import React, { useEffect } from "react";
import { X, Phone, Sparkles, User, Globe } from "lucide-react";
import { cn } from "@/lib/utils";
import { isSafeMediaUrl, safeMediaUrl } from "@/lib/safeMediaUrl";
import ConversationAvatar from "@/components/inbox/ConversationAvatar";
import MessengerDetails from "@/components/inbox/MessengerDetails";

// Contact drawer for the non-WhatsApp channels (WhatsApp has its own
// ContactInfoPanel). B-01/B-02: this drawer used to INVENT facts — a literal
// fallback phone number, a handle fabricated from the customer's name, an
// unconditional Telegram "online" — and had no Web Chat branch at all, so
// that channel opened a blank panel with no close button. It now renders
// only server facts and omits a row when the fact is unknown. The dead
// WhatsApp branch (invented About/encryption/starred rows) is deleted.
export default function ChannelContactDrawer({
  isOpen,
  onClose,
  channel,
  conversation,
  lang = "ar",
  onOpenCustomerProfile,
  onListStateChange,
  onSearch,
  onTheme,
}) {
  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen, onClose]);

  if (!isOpen || !conversation) return null;

  const isAr = lang === "ar";
  const isInstagram = channel.id === "instagram";
  const isMessenger = channel.id === "messenger";
  const isTelegram = channel.id === "telegram";
  const isWebChat = channel.id === "webchat";

  const customerName = conversation.customer || (isAr ? "عميل المتجر" : "Store Customer");
  // Real facts only: no fallback phone, no handle derived from the name.
  const customerPhone = conversation.phone || conversation.customer_phone || "";
  const rawHandle = conversation.handle || conversation.username || "";
  const handle = rawHandle ? `@${String(rawHandle).replace(/^@/, "")}` : "";
  const messages = conversation.messages || [];
  const hasCustomerRecord = Boolean(conversation.customerId || conversation.customer_id);

  // Shared media from the LOADED messages only — labelled as such (B-38),
  // never presented as a conversation total. F22: a message whose mediaUrl
  // fails the allowlist is dropped so no unsafe URL reaches an <img> src.
  const sharedMedia = messages.filter((m) =>
    m.mediaUrl ? isSafeMediaUrl(m.mediaUrl) : m.mediaType === "image",
  );

  const profileButton = hasCustomerRecord ? (
    <button
      type="button"
      onClick={() => { onClose(); onOpenCustomerProfile?.(conversation); }}
      className="flex h-10 w-full items-center justify-center gap-3 rounded-xl border border-primary/30 bg-primary/5 text-[12.5px] font-semibold text-primary transition-colors hover:bg-primary/10"
    >
      <Sparkles className="h-4 w-4" />
      <span>{isAr ? "فتح سجل العميل الكامل" : "Full customer record"}</span>
    </button>
  ) : (
    <p className="text-center text-[12px] text-muted-foreground">
      {isAr
        ? "لا يوجد سجل عميل مرتبط بهذه المحادثة بعد."
        : "No customer record is linked to this conversation yet."}
    </p>
  );

  const header = (title) => (
    <div className="flex h-[60px] shrink-0 items-center justify-between border-b border-border px-4">
      <h3 className="text-[15px] font-bold">{title}</h3>
      <button
        type="button"
        onClick={onClose}
        aria-label={isAr ? "إغلاق" : "Close"}
        className="grid h-11 w-11 place-items-center rounded-full hover:bg-surface"
      >
        <X className="h-5 w-5" />
      </button>
    </div>
  );

  const factRows = (
    <div className="space-y-4">
      {customerPhone && (
        <div className="flex items-center gap-3 text-[13px]">
          <Phone className="h-4 w-4 text-muted-foreground" />
          <div>
            <div className="font-medium" dir="ltr">{customerPhone}</div>
            <div className="text-[11px] text-muted-foreground">{isAr ? "الهاتف" : "Phone"}</div>
          </div>
        </div>
      )}
      {handle && (
        <div className="flex items-center gap-3 text-[13px]">
          <User className="h-4 w-4 text-muted-foreground" />
          <div>
            <div className="font-medium" dir="ltr">{handle}</div>
            <div className="text-[11px] text-muted-foreground">{isAr ? "اسم المستخدم" : "Username"}</div>
          </div>
        </div>
      )}
      {!customerPhone && !handle && (
        <p className="text-[12.5px] text-muted-foreground">
          {isAr ? "لا توجد بيانات تواصل إضافية مسجلة." : "No extra contact details recorded."}
        </p>
      )}
    </div>
  );

  const sharedMediaBlock = (
    <div className="space-y-4">
      <div className="text-[12.5px] font-semibold text-muted-foreground">
        {isAr
          ? `الصور المشتركة في الرسائل المحمّلة (${sharedMedia.length})`
          : `Shared photos in loaded messages (${sharedMedia.length})`}
      </div>
      {sharedMedia.length > 0 ? (
        <div className="grid grid-cols-3 gap-3">
          {sharedMedia.slice(0, 9).map((m, idx) => (
            <div key={m.id || idx} className="aspect-square overflow-hidden rounded-md bg-surface">
              {m.mediaUrl && safeMediaUrl(m.mediaUrl) ? (
                <img src={safeMediaUrl(m.mediaUrl)} alt="" loading="lazy" className="h-full w-full object-cover" />
              ) : (
                <div className="grid h-full place-items-center text-xs text-muted-foreground">
                  {isAr ? "صورة" : "Photo"}
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <p className="py-2 text-center text-[12px] text-muted-foreground">
          {isAr ? "لا توجد صور في الرسائل المحمّلة" : "No photos in the loaded messages"}
        </p>
      )}
    </div>
  );

  return (
    <div
      role="dialog"
      aria-label={isAr ? "معلومات جهة الاتصال" : "Contact info"}
      className={cn("inbox-panel-in absolute inset-y-0 right-0 z-40 flex w-full flex-col overflow-hidden border-l border-border bg-card text-foreground shadow-2xl animate-in slide-in-from-right duration-200", isInstagram ? "sm:w-[340px]" : "sm:w-[360px] md:w-[380px]")}
      dir={isAr ? "rtl" : "ltr"}
    >
      {isMessenger ? (
        <MessengerDetails
          conversation={conversation}
          customerName={customerName}
          isAr={isAr}
          onClose={onClose}
          onOpenCustomerProfile={hasCustomerRecord ? onOpenCustomerProfile : undefined}
          onSearch={onSearch}
          onTheme={onTheme}
        />
      ) : isInstagram ? (
        <div className="flex min-h-0 flex-1 flex-col">
          {header(isAr ? "التفاصيل" : "Details")}
          <div className="flex-1 space-y-4 overflow-y-auto scrollbar-thin p-4">
            <div className="space-y-4 py-3 text-center">
              <ConversationAvatar conversation={conversation} className="mx-auto h-20 w-20 text-[22px] ring-2 ring-primary/20 ring-offset-2" />
              <div>
                <h4 className="text-[16px] font-bold leading-tight" dir="auto">{customerName}</h4>
                {handle && <div className="mt-0.5 text-[13px] text-muted-foreground" dir="ltr">{handle}</div>}
              </div>
            </div>
            {onListStateChange && (() => {
              const mutedNow = Boolean(conversation.mutedUntil) && new Date(conversation.mutedUntil) > new Date();
              const pinnedNow = Boolean(conversation.pinnedAt);
              const unreadNow = Boolean(conversation.markedUnread);
              const archivedNow = Boolean(conversation.archivedAt);
              const row = "flex min-h-11 w-full items-center justify-between border-b border-border py-2 text-start text-[14px] hover:bg-surface";
              return (
                <div role="group" aria-label={isAr ? "إجراءات المحادثة" : "Chat actions"} data-testid="ig-chat-actions">
                  <button type="button" className={row} data-testid="ig-action-pin" onClick={() => onListStateChange(conversation, { pinned: !pinnedNow })}>
                    <span>{pinnedNow ? (isAr ? "إلغاء التثبيت" : "Unpin chat") : (isAr ? "تثبيت المحادثة" : "Pin chat")}</span>
                  </button>
                  {mutedNow ? (
                    <button type="button" className={row} data-testid="ig-action-unmute" onClick={() => onListStateChange(conversation, { mute: "off" })}>
                      <span>{isAr ? "إلغاء كتم الرسائل" : "Unmute messages"}</span>
                    </button>
                  ) : (
                    <div className={cn(row, "flex-wrap gap-y-3")}>
                      <span>{isAr ? "كتم الرسائل" : "Mute messages"}</span>
                      <span className="flex gap-1 text-[12px] font-semibold text-[var(--ig-accent)]">
                        <button type="button" className="min-h-9 px-2" data-testid="ig-action-mute-8h" onClick={() => onListStateChange(conversation, { mute: "8h" })}>{isAr ? "8 ساعات" : "8 hours"}</button>
                        <button type="button" className="min-h-9 px-2" data-testid="ig-action-mute-1w" onClick={() => onListStateChange(conversation, { mute: "1w" })}>{isAr ? "أسبوع" : "1 week"}</button>
                        <button type="button" className="min-h-9 px-2" data-testid="ig-action-mute-always" onClick={() => onListStateChange(conversation, { mute: "always" })}>{isAr ? "دائمًا" : "Always"}</button>
                      </span>
                    </div>
                  )}
                  <button type="button" className={row} data-testid="ig-action-unread" onClick={() => { onListStateChange(conversation, { marked_unread: !unreadNow }); if (!unreadNow) onClose(); }}>
                    <span>{unreadNow ? (isAr ? "تعليم كمقروءة" : "Mark as read") : (isAr ? "تعليم كغير مقروءة" : "Mark as unread")}</span>
                  </button>
                  <button type="button" className={row} data-testid="ig-action-archive" onClick={() => { onListStateChange(conversation, { archived: !archivedNow }); if (!archivedNow) onClose(); }}>
                    <span>{archivedNow ? (isAr ? "إلغاء الأرشفة" : "Unarchive chat") : (isAr ? "أرشفة المحادثة" : "Archive chat")}</span>
                  </button>
                </div>
              );
            })()}
            {factRows}
            {sharedMediaBlock}
            <div className="border-t border-border pt-4">{profileButton}</div>
          </div>
        </div>
      ) : (
        // Telegram, Web Chat, and any future channel: one honest panel from
        // real facts (B-02 — Web Chat used to open a blank drawer).
        <div className="flex min-h-0 flex-1 flex-col">
          {header(
            isTelegram
              ? (isAr ? "معلومات المستخدم" : "User info")
              : isWebChat
                ? (isAr ? "معلومات زائر الموقع" : "Website visitor info")
                : (isAr ? "معلومات جهة الاتصال" : "Contact info"),
          )}
          <div className="flex-1 space-y-4 overflow-y-auto scrollbar-thin p-4">
            <div className="flex items-center gap-3 py-2">
              <ConversationAvatar conversation={conversation} className="h-16 w-16 text-[20px]" />
              <div className="min-w-0">
                <h4 className="truncate text-[16px] font-medium" dir="auto" title={customerName}>{customerName}</h4>
                <div className="flex items-center gap-1 text-[12px] text-muted-foreground">
                  {isWebChat && <Globe className="h-3.5 w-3.5" />}
                  <span>{channel.name}</span>
                </div>
              </div>
            </div>
            <div className="border-t border-border pt-4">{factRows}</div>
            {sharedMediaBlock}
            <div className="border-t border-border pt-4">{profileButton}</div>
          </div>
        </div>
      )}
    </div>
  );
}
