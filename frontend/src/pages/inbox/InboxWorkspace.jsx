import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { MessagesSquare, Search, SlidersHorizontal, X } from "lucide-react";
import ChannelSwitcher from "@/components/inbox/ChannelSwitcher";
import ChannelChat from "@/components/inbox/ChannelChat";
import CreateOrderFromConversation from "@/components/inbox/CreateOrderFromConversation";
import ConversationAvatar from "@/components/inbox/ConversationAvatar";
import MessengerRowText from "@/components/inbox/MessengerRowText";
import ChatList from "@/components/inbox/whatsapp/ChatList";
import IncomingCall from "@/components/inbox/whatsapp/IncomingCall";
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { CHAT_LIST_MIN_WIDTH, CHAT_LIST_MAX_WIDTH, useInbox } from "./InboxProvider";
import ContextMenuPortal from "@/components/inbox/ContextMenuPortal";

/** The classic inbox screen (list + chat + channel rail). Unchanged look. */
export default function InboxWorkspace({ embedded = false }) {
  const {
    FILTERS,
    activeChannel,
    activeChannelReadOnly,
    hideConnectionNotices,
    approvalLoadError,
    assignees,
    assigneesError,
    assignConversation,
    assigning,
    changeListState,
    toggleConversationClosed,
    closingIds,
    channel,
    channelStatus,
    channels,
    chatListWidth,
    connectedCount,
    countsByChannel,
    pendingApprovalCount,
    setError,
    conversations,
    current,
    decideApproval,
    demoAccount,
    error,
    filter,
    finishChatListResize,
    handleReact,
    handleRetryMessage,
    handleResizeKeyDown,
    handleResizePointerDown,
    handleResizePointerMove,
    handleSend,
    inboxCursor,
    inboxLoadError,
    inboxMoreError,
    inboxSplitRef,
    instagramAccountIdentity,
    instagramFolder,
    instagramFolders,
    isFacebook,
    isInstagram,
    isMessenger,
    isResizingChatList,
    isTelegram,
    isWhatsApp,
    lang,
    loadAssignees,
    loadMoreConversations,
    loadOlderMessages,
    loadingInbox,
    loadingMessages,
    loadingMoreInbox,
    loadingOlderMessages,
    messageCursor,
    messagesError,
    messengerThemes,
    mobileChatOpen,
    pendingApproval,
    pendingDecision,
    query,
    reloadInbox,
    reloadApprovals,
    selectConversation,
    sending,
    setActiveChannel,
    setActiveId,
    setApprovalLoadError,
    setFilter,
    setInboxRetryAttempt,
    setInstagramFolder,
    setMessageRetryAttempt,
    setMessengerThemes,
    setMobileChatOpen,
    setQuery,
    setTelegramListScrolling,
    t,
    telegramListScrollTimerRef,
    telegramListScrolling,
    unreadByChannel,
    user,
    visibleConversations,
  } = useInbox();
  const navigate = useNavigate();
  // Instagram row right-click menu at the cursor (internal actions only).
  const [igRowMenu, setIgRowMenu] = useState(null); // { conversation, x, y }
  // Assignment views are FIHRIST's, not Instagram's: off the main surface,
  // one tap away, counts intact.
  const [igFiltersOpen, setIgFiltersOpen] = useState(false);
  // An empty Instagram folder/filter/search must not keep a thread open
  // beside an empty list, and its empty text names the actual view.
  const igListEmpty = isInstagram && !loadingInbox && visibleConversations.length === 0;
  // A search with no matches is a list state, not a thread state: the open
  // conversation stays (live defect: searching replaced the thread with a
  // no-results screen). Folder/filter emptiness still clears it.
  const shownCurrent = igListEmpty && !query.trim() ? null : current;
  const emptyListText = query.trim()
    ? (lang === "ar" ? "لا محادثات مطابقة لبحثك" : "No conversations match your search")
    : isInstagram && instagramFolder === "archived"
      ? (lang === "ar" ? "لا توجد محادثات مؤرشفة" : "No archived chats")
      : isInstagram && instagramFolder !== "primary"
        ? (lang === "ar" ? "لا توجد محادثات هنا" : "No chats here")
        : filter !== "all"
          ? (lang === "ar" ? "لا توجد محادثات في هذا العرض" : "No chats in this view")
          : t("inbox.noConversations");
  // Original shape: Facebook has its own pages (/facebook/...); the inbox
  // never draws a second copy of them.
  useEffect(() => {
    if (isFacebook) navigate("/facebook/posts", { replace: true });
  }, [isFacebook, navigate]);
  if (isFacebook) return null;

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {isWhatsApp && !activeChannelReadOnly && <IncomingCall />}
      {/* With a chat open, ChannelChat (or its send dialog) shows the error
          once; this banner is only for when no chat is on screen. */}
      {!embedded && error && !current && (
        <div role="alert" className="mb-4 flex items-start justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <span>{error}</span>
          <button type="button" aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} onClick={() => setError(null)} className="grid h-6 w-6 shrink-0 place-items-center rounded-full hover:bg-[var(--ch-hover-overlay)]"><X className="h-4 w-4" /></button>
        </div>
      )}
      <h1 className="sr-only">{t("inbox.title")}</h1>
      {/* Unconnected WhatsApp/Telegram opened on seeded demo data:
          say so plainly, above everything, for as long as it is open. */}
      {demoAccount && (
        <p role="status" data-testid="inbox-demo-banner" dir={lang === "ar" ? "rtl" : "ltr"}
          className="mb-2 shrink-0 rounded-lg border border-[var(--warm-warning-dot)]/40 bg-[var(--warm-warning-dot)]/10 px-3 py-2 text-[12.5px] font-semibold text-foreground">
          {lang === "ar"
            ? "عرض تجريبي — البيانات دي تجريبية ومفيش قناة متصلة فعليًا هنا"
            : "Demo preview — this data is seeded and no channel is actually connected here"}
        </p>
      )}
      {activeChannelReadOnly && !hideConnectionNotices && (
        <p
          role="status"
          data-testid="channel-preview-notice"
          dir={lang === "ar" ? "rtl" : "ltr"}
          className="mb-2 shrink-0 rounded-lg border border-[var(--warm-warning-dot)]/40 bg-[var(--warm-warning-dot)]/10 px-3 py-2 text-[12.5px] font-medium text-foreground"
        >
          {t("inbox.previewOnlyNotice", { name: channel?.name || activeChannel })}
        </p>
      )}
      {!embedded && approvalLoadError && (
        <div role="alert" className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <span>{approvalLoadError}</span>
          <button type="button" onClick={() => void reloadApprovals().catch((e) => setApprovalLoadError(e?.message || "Could not load pending approvals."))} className="shrink-0 underline">{t("common.retry", "Retry")}</button>
        </div>
      )}

      <div dir="ltr" className={embedded ? "flex min-h-0 flex-1 flex-col overflow-hidden" : "grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_60px] overflow-hidden"}>
      <div className="flex h-full min-h-0 min-w-0 flex-col">
      {/* No key={activeChannel}: it remounted list+chat on every channel
          switch (draft/scroll/local state lost, whole tree re-rendered)
          only to replay the entry animation. */}
      <div
        ref={inboxSplitRef}
        dir="ltr"
        style={{ "--inbox-chat-list-width": `${chatListWidth}px` }}
        className={cn(
          "inbox-channel-in grid min-h-0 flex-1 grid-cols-1",
          // One screen at a time on mobile for EVERY channel (list or
          // chat, like the real apps) — Telegram/Instagram/webchat used
          // to keep the list stacked above the chat eating a third of
          // the screen (UX-05).
          isWhatsApp
            ? "grid-rows-[minmax(0,1fr)] lg:grid-cols-[var(--inbox-chat-list-width)_1px_minmax(0,1fr)] lg:gap-0"
            : "gap-0 grid-rows-[minmax(0,1fr)] lg:grid-cols-[var(--inbox-chat-list-width)_5px_minmax(0,1fr)] lg:grid-rows-1"
        )}
      >
        <div className={cn(
          "bg-card border flex-col min-h-0 overflow-hidden",
          isWhatsApp ? "rounded-none border-0 bg-[var(--wa-bg-panel)]" : isTelegram ? "rounded-none border-0 border-r border-[color:var(--tg-divider)] bg-[var(--tg-panel)]" : isInstagram ? "rounded-none border-0 border-r border-[color:var(--ig-border)] bg-[var(--ig-bg)]" : isMessenger ? "rounded-none border-0 border-r border-[color:var(--ms-divider)] bg-[var(--ms-bg)]" : "rounded-2xl border-border",
          mobileChatOpen ? "hidden lg:flex" : "flex"
        )}>
          {isWhatsApp ? (
            loadingInbox ? (
              <ListSkeleton label={t("common.loading")} />
            ) : inboxLoadError ? (
              <div role="alert" className="m-3 rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-center text-[12.5px] text-destructive">
                <p>{inboxLoadError}</p>
                <button type="button" onClick={() => setInboxRetryAttempt((attempt) => attempt + 1)} className="mt-2 font-medium underline">
                  {t("common.retry", "Retry")}
                </button>
              </div>
            ) : (
              <ChatList
                rows={conversations}
                query={query}
                onQueryChange={setQuery}
                tab={filter}
                onTabChange={setFilter}
                serverCounts={countsByChannel.whatsapp}
                currentUserId={user?.id}
                activeId={current?.id}
                lang={lang}
                ConversationAvatar={ConversationAvatar}
                onOpen={(conversation) => { selectConversation(conversation); setMobileChatOpen(true); }}
                onStartChat={async ({ phone, name }) => {
                  const started = await api("/conversations/start", { method: "POST", body: { channel: "whatsapp", phone, name: name || null } });
                  await reloadInbox();
                  if (started?.conversation_id) { setActiveId(started.conversation_id); setMobileChatOpen(true); }
                }}
                onChange={changeListState}
                footer={(loadingMoreInbox || inboxMoreError || inboxCursor) ? (
                  <div className="px-3 py-2 text-center text-[11.5px] text-muted-foreground">
                    {inboxMoreError ? (
                      <button type="button" onClick={() => void loadMoreConversations()} className="text-primary hover:underline">{t("common.retry", "Retry")}</button>
                    ) : loadingMoreInbox ? t("common.loading") : (
                      <button type="button" onClick={() => void loadMoreConversations()} className="text-primary hover:underline">{t("inbox.loadMore", "Load more conversations")}</button>
                    )}
                  </div>
                ) : null}
              />
            )
          ) : (
          <>
          <div dir={lang === "ar" ? "rtl" : "ltr"} className={cn(isTelegram ? "space-y-0 p-2" : isInstagram ? "space-y-3 px-4 pb-3 pt-4" : isMessenger ? "space-y-3 p-4" : "space-y-2.5 p-3", isWhatsApp ? "border-b border-[var(--wa-divider)]" : isTelegram ? "border-b border-[var(--tg-divider-2)]" : isInstagram ? "border-b border-[var(--ig-separator)]" : isMessenger ? "border-b border-[var(--ms-divider)]" : "border-b border-border")}>
            {isInstagram && <div className="flex items-center justify-between"><h2 className="text-[19px] font-semibold tracking-tight text-[var(--ig-ink)]">{lang === "ar" ? "الرسائل" : "Messages"}</h2>{instagramAccountIdentity && <span dir="ltr" className="text-[12px] font-semibold text-[var(--ig-faint)]">{instagramAccountIdentity.startsWith("@") ? instagramAccountIdentity : `@${instagramAccountIdentity}`}</span>}</div>}
            {isMessenger && <h2 className="text-[20px] font-bold tracking-[-0.02em] text-[var(--ms-text)]">{lang === "ar" ? "المحادثات" : "Chats"}</h2>}
            <div className="relative">
              <Search className={cn("absolute top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground", (isWhatsApp || isInstagram || isMessenger) && lang === "ar" ? "right-3" : "left-3")} />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                dir={isWhatsApp || isInstagram || isMessenger ? (lang === "ar" ? "rtl" : "ltr") : undefined}
                aria-label={t("inbox.search")}
                placeholder={t("inbox.search")}
                className={cn(
                  "w-full h-9 text-[13px] placeholder:text-muted-foreground focus:outline-hidden focus:ring-2 focus:ring-ring/30",
                  isTelegram ? "h-9 rounded-full border border-transparent bg-[var(--tg-search)]" : "rounded-lg",
                  (isWhatsApp || isInstagram || isMessenger) && lang === "ar" ? "pr-9 pl-3 text-right" : "pl-9 pr-3",
                  isWhatsApp ? "bg-[var(--wa-search)] border border-[var(--wa-search)]" : isInstagram ? "bg-[var(--ig-fill)] border border-[var(--ig-fill)] rounded-lg" : isMessenger ? "bg-[var(--ms-hover)] border border-[var(--ms-hover)] rounded-full" : !isTelegram && "bg-surface border border-border"
                )}
              />
              {query && (
                <button type="button" onClick={() => setQuery("")} aria-label={lang === "ar" ? "مسح البحث" : "Clear search"} className="absolute end-2 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-[var(--ch-hover-overlay)]">
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
            {isInstagram ? (
              <>
              <div role="tablist" aria-label={lang === "ar" ? "مجلدات الرسائل" : "Message folders"} className="no-scrollbar flex items-center justify-between gap-0.5 overflow-x-auto">
                {instagramFolders.map((folder) => <button key={folder.id} type="button" role="tab" aria-selected={instagramFolder === folder.id} onClick={() => { setInstagramFolder(folder.id); setActiveId(null); }} className={cn("shrink-0 whitespace-nowrap px-1.5 py-1.5 text-[12px] font-semibold", instagramFolder === folder.id ? "border-b-2 border-[var(--ig-ink)] text-[var(--ig-ink)]" : "border-b-2 border-transparent text-[var(--ig-faint)] hover:text-[var(--ig-ink)]")}>{folder.label}</button>)}
              </div>
              <div className="flex items-center gap-2">
                <button type="button" data-testid="ig-assignment-toggle" aria-expanded={igFiltersOpen} onClick={() => setIgFiltersOpen((v) => !v)}
                  className={cn("inbox-press flex shrink-0 items-center gap-1.5 rounded-full px-2 py-1 text-[12px] font-semibold text-[var(--ig-faint)] transition-colors hover:bg-[var(--ig-hover)] hover:text-[var(--ig-ink)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ig-accent)]", (igFiltersOpen || filter !== "all") && "bg-[var(--ig-hover)] text-[var(--ig-ink)]")}>
                  <SlidersHorizontal className="h-3.5 w-3.5" />
                  {lang === "ar" ? "تصفية الإسناد" : "Assignment"}
                  {filter !== "all" && <span className="h-1.5 w-1.5 rounded-full bg-[var(--ig-accent)]" />}
                </button>
                {igFiltersOpen && <div className="inbox-menu-in"><AssignmentFilterRow FILTERS={FILTERS} filter={filter} setFilter={setFilter} lang={lang} variant="instagram" /></div>}
              </div>
              </>
            ) : isTelegram ? (
              <AssignmentFilterRow FILTERS={FILTERS} filter={filter} setFilter={setFilter} lang={lang} variant="telegram" />
            ) : (
              <ResponsiveFilterRow FILTERS={FILTERS} filter={filter} setFilter={setFilter} lang={lang} isWhatsApp={isWhatsApp} isMessenger={isMessenger} />
            )}
          </div>
          <div
            dir={lang === "ar" ? "rtl" : "ltr"}
            className={cn(
              "flex-1 overflow-y-auto scrollbar-thin",
              isWhatsApp ? "bg-[var(--wa-bg-panel)]" : isInstagram && "bg-[var(--ig-bg)]",
              isTelegram && "telegram-transient-scrollbar",
              isTelegram && telegramListScrolling && "is-scrolling"
            )}
            onKeyDown={(event) => {
              // B-39: arrow keys move between conversations.
              if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
              const index = visibleConversations.findIndex((row) => row.id === current?.id);
              const next = visibleConversations[index + (event.key === "ArrowDown" ? 1 : -1)];
              if (next) { event.preventDefault(); selectConversation(next); }
            }}
            onScroll={(event) => {
              const node = event.currentTarget;
              if (isTelegram) {
                setTelegramListScrolling(true);
                clearTimeout(telegramListScrollTimerRef.current);
                telegramListScrollTimerRef.current = setTimeout(() => setTelegramListScrolling(false), 800);
              }
              if (node.scrollHeight - node.scrollTop - node.clientHeight < 120) void loadMoreConversations();
            }}
          >
            {loadingInbox ? (
              <ListSkeleton label={t("common.loading")} />
            ) : inboxLoadError ? (
              <div role="alert" className="m-3 rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-center text-[12.5px] text-destructive">
                <p>{inboxLoadError}</p>
                <button type="button" onClick={() => setInboxRetryAttempt((attempt) => attempt + 1)} className="mt-2 font-medium underline">
                  {t("common.retry", "Retry")}
                </button>
              </div>
            ) : visibleConversations.length === 0 ? (
              <div className="py-8 text-center px-4">
                <MessagesSquare aria-hidden="true" data-testid="inbox-empty-icon" className="mx-auto mb-2 h-5 w-5 text-muted-foreground" />
                <p className="text-[13px] text-muted-foreground" data-testid="inbox-empty-text">{emptyListText}</p>
              </div>
            ) : visibleConversations.map((conversation) => (
              <button
                key={conversation.id}
                type="button"
                aria-pressed={current?.id === conversation.id}
                onContextMenu={isInstagram ? (event) => { event.preventDefault(); setIgRowMenu({ conversation, x: event.clientX, y: event.clientY }); } : undefined}
                onClick={() => { selectConversation(conversation); setMobileChatOpen(true); }}
                className={cn(
                  "w-full flex border-b transition-colors",
                  isTelegram ? "min-h-[58px] gap-3 px-2 py-1.5" : isInstagram ? "min-h-[72px] gap-3 px-3.5 py-2.5" : isMessenger ? "min-h-[72px] gap-3 px-3.5 py-2.5" : "gap-3 px-3 py-2.5",
                  isWhatsApp ? "border-[var(--wa-bg-chip)] hover:bg-[var(--wa-bg-hover)]" : isTelegram ? "border-[var(--tg-divider)] hover:bg-[var(--tg-row-hover)]" : isInstagram ? "border-transparent hover:bg-[var(--ig-hover)]" : isMessenger ? "border-[var(--ms-divider)] hover:bg-[var(--fb-hover)]" : "border-border/60 hover:bg-surface/60",
                  isWhatsApp || isTelegram || isInstagram || isMessenger ? (lang === "ar" ? "text-right" : "text-left") : "text-left",
                  current?.id === conversation.id && (isWhatsApp ? "bg-[var(--wa-search)]" : isTelegram ? "bg-[var(--tg-selected)] text-white hover:bg-[var(--tg-selected)]" : isInstagram ? "bg-[var(--ig-fill)]" : isMessenger ? "bg-[var(--ms-selected)]" : "bg-primary/5")
                )}
              >
                <div className="relative shrink-0">
                  {isInstagram ? (
                    <div className={cn("rounded-full p-[2px]", (conversation.hasStory || conversation.story?.available || conversation.story_available) ? "bg-[conic-gradient(from_45deg,var(--ig-story-1),var(--ig-story-2),var(--ig-pink),var(--ig-story-4),var(--ig-story-5),var(--ig-story-1))]" : "border border-[var(--ig-separator)]")}><ConversationAvatar conversation={conversation} className={cn("h-11 w-11 text-[12px]", (conversation.hasStory || conversation.story?.available || conversation.story_available) && "border-2 border-[var(--ig-bg)]")} /></div>
                  ) : isTelegram ? (
                    <ConversationAvatar conversation={conversation} className="h-10 w-10 text-[12px]" />
                  ) : isMessenger ? (
                    <ConversationAvatar conversation={conversation} className="h-12 w-12 text-[13px]" />
                  ) : (
                    <div className={cn("rounded-full grid place-items-center text-[12px] font-semibold text-white", isWhatsApp ? "h-12 w-12 text-[var(--wa-text-icon)]" : "h-11 w-11")} style={{ background: conversation.color, color: isWhatsApp ? "var(--wa-text-icon)" : channel === "webchat" ? "hsl(var(--primary-foreground))" : "var(--ch-on-accent)" }}>
                      {conversation.initials}
                    </div>
                  )}
                </div>
                {isMessenger ? <MessengerRowText conversation={conversation} lang={lang} /> : (
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <span dir={isWhatsApp || isTelegram || isMessenger ? "auto" : undefined} title={conversation.customer} className={cn("min-w-0 truncate", isWhatsApp ? "text-[14px] font-medium text-[var(--wa-text)]" : isTelegram ? "text-[14px] font-medium" : "text-[13px] font-medium")}>{conversation.customer}</span>
                    <span dir={isWhatsApp || isTelegram || isInstagram ? "ltr" : undefined} className={cn("shrink-0", isWhatsApp ? "text-[11px] text-[var(--wa-text-secondary)]" : isTelegram ? current?.id === conversation.id ? "text-[11px] text-white/85" : "text-[11px] text-[var(--tg-secondary-2)]" : isInstagram ? "text-[10.5px] text-[var(--ig-faint)]" : "text-[11px] text-muted-foreground")}>{conversation.time}</span>
                  </div>
                  {isInstagram ? (
                    <div className="mt-0.5 flex min-w-0 items-center gap-2"><p dir={lang === "ar" ? "rtl" : "ltr"} title={conversation.preview} className="min-w-0 flex-1 truncate text-start text-[12px] text-[var(--ig-faint)] [unicode-bidi:isolate]"><bdi>{conversation.lastDirection === "outbound" ? `${lang === "ar" ? "أنت" : "You"}: ${conversation.preview}` : conversation.preview}</bdi></p>{conversation.unread > 0 && <span aria-label={lang === "ar" ? "رسائل غير مقروءة" : "Unread message"} className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--ig-accent)]" />}</div>
                  ) : isTelegram ? (
                    <div className="mt-0.5 flex min-w-0 items-center gap-3">
                      <p dir="auto" className={cn("min-w-0 flex-1 truncate text-[11.5px]", current?.id === conversation.id ? "text-white/90" : "text-[var(--tg-secondary-2)]")}>{conversation.preview}</p>
                      {conversation.unread > 0 && <span className="min-w-5 rounded-full bg-[var(--tg-accent)] px-1.5 py-0.5 text-center text-[10px] font-semibold tabular-nums text-white">{conversation.unread > 99 ? "99+" : conversation.unread}</span>}
                    </div>
                  ) : <p dir={isWhatsApp || isMessenger ? "auto" : undefined} className={cn("truncate mt-0.5", isWhatsApp ? "text-[12px] text-[var(--wa-text-secondary)]" : "text-[12px] text-muted-foreground")}>{conversation.preview}</p>}
                  {filter === "waiting" && (conversation.lastCustomerMessageAt || conversation.lastAt) && (
                    <span data-testid="inbox-waiting-age" className="mt-1 inline-block rounded-md bg-warning-soft px-1.5 py-0.5 text-[10px] font-semibold text-warning">
                      {waitingAgeLabel(conversation.lastCustomerMessageAt || conversation.lastAt, lang)}
                    </span>
                  )}
                  {!isTelegram && !isInstagram && <div className="mt-1 flex items-center gap-3">
                    <span className={cn("px-1.5 py-0.5 text-[10px]", isWhatsApp ? "rounded-full bg-[var(--wa-search)] text-[var(--wa-text-secondary)]" : "rounded-md bg-surface text-muted-foreground")}>
                      {t(`inbox.status.${conversation.status}`)}
                    </span>
                    {conversation.unread > 0 && (
                      <span className={cn("ml-auto text-[10px] font-semibold px-1.5 py-0.5 tabular-nums", isWhatsApp ? "min-w-5 rounded-full bg-[var(--wa-unread)] text-center text-white" : isTelegram ? "min-w-5 rounded-full bg-[var(--tg-accent)] text-center text-white" : "rounded-md bg-primary text-primary-foreground")}>
                        {conversation.unread > 99 ? "99+" : conversation.unread}
                      </span>
                    )}
                  </div>}
                </div>
                )}
              </button>
            ))}
            {(loadingMoreInbox || inboxMoreError || inboxCursor) && (
              <div className="px-3 py-2 text-center text-[11.5px] text-muted-foreground">
                {inboxMoreError ? (
                  <button type="button" onClick={() => void loadMoreConversations()} className="text-primary hover:underline">{t("common.retry", "Retry")}</button>
                ) : loadingMoreInbox ? t("common.loading") : (
                  <button type="button" onClick={() => void loadMoreConversations()} className="text-primary hover:underline">{t("inbox.loadMore", "Load more conversations")}</button>
                )}
              </div>
            )}
          </div>
          </>
          )}
          {channelStatus && connectedCount === 0 && (
            <p className="shrink-0 border-t border-border px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
              {t("inbox.noConnectedChannels", "Connect a channel in Settings → Channels to start receiving messages.")}
            </p>
          )}
        </div>

        {!isFacebook && (
          <div
            role="separator"
            aria-label={lang === "ar" ? "تغيير عرض قائمة المحادثات" : "Resize conversation list"}
            aria-orientation="vertical"
            aria-valuemin={CHAT_LIST_MIN_WIDTH}
            aria-valuemax={CHAT_LIST_MAX_WIDTH}
            aria-valuenow={chatListWidth}
            tabIndex={0}
            className={cn(
              "group relative hidden cursor-col-resize touch-none select-none border-x outline-none transition-colors lg:block",
              isMessenger ? "border-[var(--ms-divider)] bg-[var(--ms-bg)] hover:bg-[var(--ms-selected)] focus-visible:bg-[var(--ms-selected)]" : isInstagram ? "border-[var(--ig-separator)] bg-[var(--ig-bg)] hover:bg-[var(--ig-hover-pink)] focus-visible:bg-[var(--ig-hover-pink)]" : isTelegram ? "border-[var(--tg-divider-2)] bg-[var(--tg-panel)] hover:bg-[var(--tg-hover)] focus-visible:bg-[var(--tg-hover)]" : "border-x-0 bg-[var(--wa-divider)] before:absolute before:inset-y-0 before:-inset-x-1.5 before:content-[''] hover:bg-[var(--wa-green)] focus-visible:bg-[var(--wa-green)]",
              isResizingChatList && (isMessenger ? "bg-[var(--ms-selected)]" : isInstagram ? "bg-[var(--ig-hover-pink)]" : isTelegram ? "bg-[var(--tg-hover)]" : "bg-[var(--wa-bg-hover)]")
            )}
            onPointerDown={handleResizePointerDown}
            onPointerMove={handleResizePointerMove}
            onPointerUp={finishChatListResize}
            onPointerCancel={finishChatListResize}
            onLostPointerCapture={() => finishChatListResize()}
            onKeyDown={handleResizeKeyDown}
          >
            <span className={cn("absolute inset-y-0 left-1/2 w-px -translate-x-1/2 transition-colors", isMessenger ? "bg-[var(--ms-divider)] group-hover:bg-[var(--ms-accent)] group-focus-visible:bg-[var(--ms-accent)]" : isInstagram ? "bg-[var(--ig-separator)] group-hover:bg-[var(--ig-pink)] group-focus-visible:bg-[var(--ig-pink)]" : isTelegram ? "bg-[var(--tg-divider-2)] group-hover:bg-[var(--tg-accent)] group-focus-visible:bg-[var(--tg-accent)]" : "bg-[var(--wa-divider)] group-hover:bg-[var(--wa-green)] group-focus-visible:bg-[var(--wa-green)]")} />
            <span className={cn("absolute left-1/2 top-1/2 h-9 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full transition-colors", isMessenger ? "bg-[var(--ms-handle)] group-hover:bg-[var(--ms-accent)] group-focus-visible:bg-[var(--ms-accent)]" : isInstagram ? "bg-[var(--ms-handle)] group-hover:bg-[var(--ig-pink)] group-focus-visible:bg-[var(--ig-pink)]" : isTelegram ? "bg-[var(--ms-handle)] group-hover:bg-[var(--tg-accent)] group-focus-visible:bg-[var(--tg-accent)]" : "bg-[var(--wa-divider)] group-hover:bg-[var(--wa-green)] group-focus-visible:bg-[var(--wa-green)]")} />
          </div>
        )}

        <div className={cn("flex min-h-0 min-w-0 flex-1 flex-col", !mobileChatOpen && "hidden lg:flex")}>
          <ChannelChat
          headerAction={shownCurrent ? (
            <CreateOrderFromConversation
              key={shownCurrent.id}
              conversation={shownCurrent}
          emptyStateText={igListEmpty && !query.trim() ? emptyListText : ""}
              channel={activeChannel}
            />
          ) : null}
          channel={channel}
          lang={lang}
          className="min-h-0"
          onBack={() => setMobileChatOpen(false)}
          messengerThemeId={shownCurrent ? messengerThemes[shownCurrent.id] : undefined}
          onMessengerThemeChange={(themeId) => {
            if (!current) return;
            setMessengerThemes((previous) => ({ ...previous, [current.id]: themeId }));
          }}
          conversation={shownCurrent}
          emptyStateText={igListEmpty && !query.trim() ? emptyListText : ""}
          approval={shownCurrent ? pendingApproval : null}
          approvalCount={pendingApprovalCount}
          loadingMessages={loadingMessages}
          loadingOlderMessages={loadingOlderMessages}
          hasOlderMessages={Boolean(messageCursor)}
          onLoadOlderMessages={loadOlderMessages}
          messagesError={messagesError?.conversationId === current?.id && messagesError?.channelId === activeChannel ? messagesError.message : ""}
          onRetryMessages={() => setMessageRetryAttempt((attempt) => attempt + 1)}
          sending={sending}
          readOnlyReason={activeChannelReadOnly ? t("inbox.sendDisabledNotConnected") : ""}
          hideConnectionNotices={hideConnectionNotices}
          pendingDecision={pendingDecision}
          error={null}
          sendError={error || ""}
          onDismissSendError={() => setError(null)}
          t={t}
          onSend={handleSend}
          onReact={handleReact}
          onRetryMessage={handleRetryMessage}
          onListStateChange={changeListState}
          onToggleConversationClosed={toggleConversationClosed}
          conversationStatusBusy={current ? closingIds.has(current.id) : false}
          assignees={assignees}
          assigneesError={assigneesError}
          currentUserId={user?.id}
          assigning={assigning}
          onAssign={assignConversation}
          onLoadAssignees={loadAssignees}
          pinnedCount={isWhatsApp ? conversations.filter((row) => row.pinnedAt && !row.archivedAt).length : 0}
          onApprove={() => decideApproval(pendingApproval, "APPROVED")}
          onDecline={() => decideApproval(pendingApproval, "REJECTED")}
          />
        </div>
      </div>
      </div>
      {!embedded && <aside className="z-10 flex min-h-0 min-w-0 flex-col items-center border-l border-[var(--warm-border-rail)] bg-[var(--warm-bg)] dark:border-border dark:bg-card" aria-label={t("inbox.title")}>
        <ChannelSwitcher
          lang={lang}
          channels={channels}
          active={activeChannel}
          unreadByChannel={unreadByChannel}
          onSelect={setActiveChannel}
        />
      </aside>}
      </div>
      {igRowMenu && (() => {
        const row = igRowMenu.conversation;
        const ar = lang === "ar";
        const muted = Boolean(row.mutedUntil) && new Date(row.mutedUntil) > new Date();
        const act = (body) => () => { changeListState(row, body); setIgRowMenu(null); };
        const item = "flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--ig-hover)]";
        return (
          <ContextMenuPortal point={{ x: igRowMenu.x, y: igRowMenu.y }} onClose={() => setIgRowMenu(null)} testId="ig-row-menu"
            ariaLabel={ar ? "خيارات المحادثة" : "Chat options"} dir={ar ? "rtl" : "ltr"}
            className="inbox-menu-in min-w-[210px] overflow-hidden rounded-xl bg-white py-1.5 text-[14px] text-[var(--ig-ink)] shadow-xl ring-1 ring-[var(--ig-border)]">
            <button type="button" role="menuitem" data-testid="ig-row-pin" className={item} onClick={act({ pinned: !row.pinnedAt })}>{row.pinnedAt ? (ar ? "إلغاء التثبيت" : "Unpin chat") : (ar ? "تثبيت المحادثة" : "Pin chat")}</button>
            <button type="button" role="menuitem" data-testid="ig-row-mute" className={item} onClick={act({ mute: muted ? "off" : "8h" })}>{muted ? (ar ? "إلغاء كتم الرسائل" : "Unmute messages") : (ar ? "كتم الرسائل 8 ساعات" : "Mute messages for 8 hours")}</button>
            <button type="button" role="menuitem" data-testid="ig-row-unread" className={item} onClick={act({ marked_unread: !row.markedUnread })}>{row.markedUnread ? (ar ? "تعليم كمقروءة" : "Mark as read") : (ar ? "تعليم كغير مقروءة" : "Mark as unread")}</button>
            <button type="button" role="menuitem" data-testid="ig-row-archive" className={item} onClick={act({ archived: !row.archivedAt })}>{row.archivedAt ? (ar ? "إلغاء الأرشفة" : "Unarchive chat") : (ar ? "أرشفة المحادثة" : "Archive chat")}</button>
          </ContextMenuPortal>
        );
      })()}
    </div>
  );
}


/**
 * Filter pills that fit the flexible list width (WhatsApp-desktop
 * behaviour, live note after PR 559: Messenger's row overflowed the
 * list, clipped at the edge with horizontal scroll). As many pills as
 * fit stay visible; the rest overflow into a dropdown. Measured from
 * real pill widths, one row, never wrapped/clipped/scrolled.
 */
function ResponsiveFilterRow({ FILTERS, filter, setFilter, lang, isWhatsApp, isMessenger }) {
  const rowRef = useRef(null);
  const measureRef = useRef(null);
  const moreRef = useRef(null);
  const [visible, setVisible] = useState(2);
  const [morePoint, setMorePoint] = useState(null);
  const countsKey = FILTERS.map((f) => f.count ?? 0).join(",");
  useEffect(() => {
    const row = rowRef.current;
    const measure = measureRef.current;
    if (!row || !measure || typeof ResizeObserver === "undefined") return undefined;
    const fit = () => {
      const widths = [...measure.children].map((el) => el.getBoundingClientRect().width);
      const moreWidth = widths[FILTERS.length] || 0;
      const gap = 4;
      let used = 0;
      let count = 0;
      for (let i = 0; i < FILTERS.length; i += 1) {
        const need = widths[i] + (count ? gap : 0);
        const reserve = i < FILTERS.length - 1 ? gap + moreWidth : 0;
        if (count >= 2 && used + need + reserve > row.clientWidth) break;
        used += need;
        count += 1;
      }
      setVisible(Math.max(2, count));
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(row);
    return () => observer.disconnect();
  }, [countsKey, lang, filter, FILTERS.length]);
  const pillClass = (active) => cn(
    "inbox-pill shrink-0 whitespace-nowrap transition-colors",
    isWhatsApp
      ? cn("px-2.5 py-2 text-[12px]", active ? "border-b-2 border-[var(--wa-green)] font-semibold text-[var(--wa-green-text)]" : "border-b-2 border-transparent text-[var(--wa-text-secondary)] hover:text-[var(--wa-text)]")
      : isMessenger
        ? cn("rounded-full px-3 py-1.5 text-[12px] font-medium", active ? "bg-[var(--ms-selected)] font-semibold text-[var(--ms-accent-text)]" : "text-[var(--ms-secondary)] hover:bg-[var(--ms-hover)]")
        : cn("px-2.5 py-1 rounded-md text-[12px] font-medium", active ? "bg-primary text-primary-foreground" : "bg-surface text-muted-foreground hover:text-foreground"),
  );
  // Counts always render, zero included (WhatsApp parity; live note after
  // PR 561: Messenger approvals/mine hid their 0). Server counts are
  // whole-inbox; undefined only before the first answer lands.
  const label = (item, counted = false) => (<>{item.label}<bdi data-testid={counted ? `filter-count-${item.id}` : undefined} className="ms-1 tabular-nums">{item.count ?? 0}</bdi></>);
  const overflow = FILTERS.slice(visible);
  const activeOverflow = overflow.find((item) => item.id === filter);
  return (
    <div ref={rowRef} dir={lang === "ar" ? "rtl" : "ltr"} data-testid="responsive-filters"
      className={cn("relative flex flex-nowrap gap-1 overflow-hidden", isWhatsApp && "-mb-3 border-b border-[var(--wa-divider)]")}>
      <div ref={measureRef} aria-hidden="true" className="pointer-events-none absolute -top-40 flex gap-1 opacity-0">
        {FILTERS.map((item) => <button key={item.id} type="button" tabIndex={-1} className={pillClass(filter === item.id)}>{label(item)}</button>)}
        <button type="button" tabIndex={-1} className={pillClass(Boolean(activeOverflow))}>{activeOverflow ? label(activeOverflow) : (lang === "ar" ? "فلاتر أخرى" : "More filters")} ▾</button>
      </div>
      {FILTERS.slice(0, visible).map((item) => (
        <button key={item.id} type="button" aria-pressed={filter === item.id} data-testid={`filter-${item.id}`}
          onClick={() => setFilter(item.id)} className={pillClass(filter === item.id)}>{label(item, true)}</button>
      ))}
      {overflow.length > 0 && (
        <button ref={moreRef} type="button" data-testid="filter-more" aria-haspopup="menu" aria-expanded={Boolean(morePoint)}
          aria-label={lang === "ar" ? "فلاتر أخرى" : "More filters"}
          onClick={() => {
            if (morePoint) { setMorePoint(null); return; }
            const r = moreRef.current?.getBoundingClientRect();
            if (r) setMorePoint({ x: lang === "ar" ? r.right : r.left, y: r.bottom + 6 });
          }}
          className={pillClass(Boolean(activeOverflow))}>
          {activeOverflow ? label(activeOverflow, true) : (lang === "ar" ? "فلاتر أخرى" : "More filters")} ▾
        </button>
      )}
      <ContextMenuPortal point={morePoint} onClose={() => setMorePoint(null)} testId="filter-more-menu"
        dir={lang === "ar" ? "rtl" : "ltr"}
        className="inbox-menu-in min-w-[190px] overflow-hidden rounded-xl bg-[var(--ch-generic-surface)] py-1.5 shadow-lg ring-1 ring-black/10">
        {overflow.map((item) => (
          <button key={item.id} type="button" role="menuitem" data-testid={`filter-more-${item.id}`}
            onClick={() => { setFilter(item.id); setMorePoint(null); }}
            className={cn("flex w-full items-center justify-between gap-3 px-4 py-2.5 text-start text-[13px] transition-colors hover:bg-black/5 dark:hover:bg-white/10", filter === item.id && "font-semibold")}>
            <span>{item.label}</span>
            <bdi data-testid={`filter-count-${item.id}`} className="tabular-nums opacity-70">{item.count ?? 0}</bdi>
          </button>
        ))}
      </ContextMenuPortal>
    </div>
  );
}

/**
 * The assignment views (all / mine / unassigned, with the server counts)
 * for the channels whose list header is the platform's own — Instagram
 * folders, Telegram's plain search. One thin row in that channel's
 * language; the folders and the list itself are untouched.
 */
function AssignmentFilterRow({ FILTERS, filter, setFilter, lang, variant }) {
  const items = FILTERS.filter((item) => ["all", "mine", "unassigned"].includes(item.id));
  return (
    <div
      role="tablist"
      aria-label={lang === "ar" ? "تصفية حسب الإسناد" : "Filter by assignment"}
      className={cn("flex flex-wrap gap-1", variant === "telegram" && "px-1 pb-1 pt-2")}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="tab"
          aria-selected={filter === item.id}
          data-testid={`assignment-filter-${item.id}`}
          onClick={() => setFilter(item.id)}
          className={cn(
            "whitespace-nowrap transition-colors",
            variant === "instagram"
              ? cn("px-2 py-1.5 text-[12px] font-semibold", filter === item.id ? "border-b-2 border-[var(--ig-ink)] text-[var(--ig-ink)]" : "border-b-2 border-transparent text-[var(--ig-faint)] hover:text-[var(--ig-ink)]")
              : cn("rounded-full px-3 py-1.5 text-[12px] font-medium", filter === item.id ? "bg-[var(--tg-selected)] text-white" : "bg-[var(--tg-search)] text-[var(--tg-secondary-2)] hover:text-[var(--tg-ink)]"),
          )}
        >
          {item.label}
          <bdi data-testid={`filter-count-${item.id}`} className="ms-1 tabular-nums">{item.count ?? 0}</bdi>
        </button>
      ))}
    </div>
  );
}

function ListSkeleton({ label }) {
  return (
    <div role="status" aria-label={label} className="space-y-1 p-4">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} aria-hidden="true" className="flex items-center gap-3 px-2 py-2.5">
          <span className="h-11 w-11 shrink-0 animate-pulse rounded-full bg-muted" />
          <span className="min-w-0 flex-1 space-y-4">
            <span className="block h-3.5 w-2/3 animate-pulse rounded bg-muted" />
            <span className="block h-3 w-1/2 animate-pulse rounded bg-muted" />
          </span>
        </div>
      ))}
      <span className="sr-only">{label}</span>
    </div>
  );
}

/** "Waiting 2h" — how long the customer has been waiting for a reply. */
export function waitingAgeLabel(since, lang) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(since).getTime()) / 60000));
  if (lang === "ar") {
    if (minutes < 60) return `مستني من ${Math.max(minutes, 1)} دقيقة`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `مستني من ${hours} ساعة`;
    return `مستني من ${Math.floor(hours / 24)} يوم`;
  }
  if (minutes < 60) return `Waiting ${Math.max(minutes, 1)}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `Waiting ${hours}h`;
  return `Waiting ${Math.floor(hours / 24)}d`;
}
