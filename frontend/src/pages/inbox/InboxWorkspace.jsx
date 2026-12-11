import React from "react";
import { Link } from "react-router-dom";
import { MessagesSquare, Search, X } from "lucide-react";
import ChannelSwitcher from "@/components/inbox/ChannelSwitcher";
import ChannelChat from "@/components/inbox/ChannelChat";
import ConversationAvatar from "@/components/inbox/ConversationAvatar";
import MessengerRowText from "@/components/inbox/MessengerRowText";
import ChatList from "@/components/inbox/whatsapp/ChatList";
import { cn } from "@/lib/utils";
import { CHAT_LIST_MIN_WIDTH, CHAT_LIST_MAX_WIDTH, useInbox } from "./InboxProvider";

/** The classic inbox screen (list + chat + channel rail). Unchanged look. */
export default function InboxWorkspace({ embedded = false }) {
  const {
    FILTERS,
    activeChannel,
    approvalLoadError,
    changeListState,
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
    isAllChannels,
    isInstagram,
    isMessenger,
    isResizingChatList,
    isTelegram,
    isWhatsApp,
    lang,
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
    visibleConversations,
  } = useInbox();

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {!embedded && error && (
        <div role="alert" className="mb-4 flex items-start justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <span>{error}</span>
          <button type="button" aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} onClick={() => setError(null)} className="grid h-6 w-6 shrink-0 place-items-center rounded-full hover:bg-black/5"><X className="h-4 w-4" /></button>
        </div>
      )}
      <h1 className="sr-only">{t("inbox.title")}</h1>
      {!embedded && approvalLoadError && (
        <div role="alert" className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <span>{approvalLoadError}</span>
          <button type="button" onClick={() => void reloadApprovals().catch((e) => setApprovalLoadError(e?.message || "Could not load pending approvals."))} className="shrink-0 underline">{t("common.retry", "Retry")}</button>
        </div>
      )}

      <div dir="ltr" className={embedded ? "flex min-h-0 flex-1 flex-col overflow-hidden" : "grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_64px] overflow-hidden"}>
      <div className="flex h-full min-h-0 min-w-0 flex-col">
      <div
        ref={inboxSplitRef}
        dir="ltr"
        style={{ "--inbox-chat-list-width": `${chatListWidth}px` }}
        className={cn(
          "grid min-h-0 flex-1 grid-cols-1",
          // B-09: one mobile pattern for every channel — full-screen list,
          // full-screen chat with a back button; side-by-side only on lg.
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
                activeId={current?.id}
                lang={lang}
                ConversationAvatar={ConversationAvatar}
                onOpen={(conversation) => { selectConversation(conversation); setMobileChatOpen(true); }}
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
          <div dir={lang === "ar" ? "rtl" : "ltr"} className={cn(isTelegram ? "space-y-0 p-2" : isInstagram ? "space-y-4 px-4 pb-3 pt-4" : isMessenger ? "space-y-4 p-4" : "space-y-4 p-4", isWhatsApp ? "border-b border-[#d1d7db]" : isTelegram ? "border-b border-[#e4e9ec]" : isInstagram ? "border-b border-[#dbdbdb]" : isMessenger ? "border-b border-[#e4e6eb]" : "border-b border-border")}>
            {isInstagram && <div className="flex items-center justify-between"><h2 className="text-[19px] font-semibold tracking-tight text-[#262626]">{lang === "ar" ? "الرسائل" : "Messages"}</h2>{instagramAccountIdentity && <span dir="ltr" className="text-[12px] font-semibold text-[#8e8e8e]">{instagramAccountIdentity.startsWith("@") ? instagramAccountIdentity : `@${instagramAccountIdentity}`}</span>}</div>}
            {isMessenger && <h2 className="text-[20px] font-bold tracking-[-0.02em] text-[#050505]">{lang === "ar" ? "المحادثات" : "Chats"}</h2>}
            {isAllChannels && <h2 className="text-[20px] font-bold tracking-[-0.02em]">{lang === "ar" ? "كل القنوات" : "All channels"}</h2>}
            {!isInstagram && !isMessenger && !isAllChannels && !isTelegram && <h2 title={channel.name} className="truncate text-[20px] font-bold tracking-[-0.02em]">{channel.name}</h2>}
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
                  isTelegram ? "h-9 rounded-full border border-transparent bg-[#f1f1f1]" : "rounded-lg",
                  (isWhatsApp || isInstagram || isMessenger) && lang === "ar" ? "pr-9 pl-3 text-right" : "pl-9 pr-3",
                  isWhatsApp ? "bg-[#f0f2f5] border border-[#f0f2f5]" : isInstagram ? "bg-[#efefef] border border-[#efefef] rounded-lg" : isMessenger ? "bg-[#f0f2f5] border border-[#f0f2f5] rounded-full" : !isTelegram && "bg-surface border border-border"
                )}
              />
              {query && (
                <button type="button" onClick={() => setQuery("")} aria-label={lang === "ar" ? "مسح البحث" : "Clear search"} className="absolute end-2 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-black/5">
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
            {isInstagram ? (
              <div role="tablist" aria-label={lang === "ar" ? "مجلدات الرسائل" : "Message folders"} className="flex flex-wrap items-center gap-1">
                {instagramFolders.map((folder) => { const n = folder.id === "archived" ? conversations.filter((c) => c.archivedAt).length : conversations.filter((c) => !c.archivedAt && (c.folder || "primary") === folder.id).length; return <button key={folder.id} type="button" role="tab" disabled={instagramFolder !== folder.id && n === 0} aria-selected={instagramFolder === folder.id} onClick={() => { setInstagramFolder(folder.id); setActiveId(null); }} className={cn("whitespace-nowrap px-2 py-1.5 text-[12px] font-semibold disabled:cursor-not-allowed disabled:opacity-40", instagramFolder === folder.id ? "border-b-2 border-[#262626] text-[#262626]" : "border-b-2 border-transparent text-[#8e8e8e] hover:text-[#262626]")}>{folder.label} <span className="tabular-nums opacity-70">{n}</span></button>; })}
              </div>
            ) : !isTelegram && <div className={cn("flex flex-wrap gap-1", isWhatsApp && "-mb-3 border-b border-[#d1d7db]")}>
              {FILTERS.map((item) => {
                const counts = isAllChannels
                  ? (Object.keys(countsByChannel).length ? Object.values(countsByChannel).reduce((acc, c) => ({ total: acc.total + (c?.total || 0), waiting: acc.waiting + (c?.waiting || 0), approvals: acc.approvals + (c?.approvals || 0), unread: acc.unread + (c?.unread || 0), mine: acc.mine + (c?.mine || 0), unassigned: acc.unassigned + (c?.unassigned || 0) }), { total: 0, waiting: 0, approvals: 0, unread: 0, mine: 0, unassigned: 0 }) : null)
                  : countsByChannel[activeChannel];
                const n = !counts ? null : item.id === "all" ? counts.total : counts[item.id] ?? null;
                const disabled = item.id !== "all" && filter !== item.id && (n === null || n === 0);
                return (
                <button
                  key={item.id}
                  type="button"
                  disabled={disabled}
                  aria-pressed={filter === item.id}
                  onClick={() => setFilter(item.id)}
                  className={cn(
                    "inline-flex h-7 items-center whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                    isWhatsApp
                      ? cn("px-2.5 py-2 text-[12px]", filter === item.id ? "border-b-2 border-[#00a884] font-semibold text-[#008f72]" : "border-b-2 border-transparent text-[#667781] hover:text-[#111b21]")
                      : isMessenger
                        ? cn("rounded-full px-3 py-1.5 text-[12px] font-medium", filter === item.id ? "bg-[#e7f3ff] font-semibold text-[#0866ff]" : "text-[#65676b] hover:bg-[#f0f2f5]")
                      : cn("px-2.5 py-1 rounded-md text-[12px] font-medium", filter === item.id ? "bg-primary text-primary-foreground" : "bg-surface text-muted-foreground hover:text-foreground")
                  )}
                >
                  {item.label}
                  <span aria-hidden={n === null} className="ms-1 inline-block min-w-[1.25ch] text-center tabular-nums opacity-80">{n === null ? "\u00a0" : n}</span>
                </button>
                );
              })}
            </div>}
          </div>
          <div
            dir={lang === "ar" ? "rtl" : "ltr"}
            className={cn(
              "flex-1 overflow-y-auto scrollbar-thin",
              (isWhatsApp || isInstagram) && "bg-white",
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
              channelStatus && connectedCount === 0 && !query.trim() && filter === "all" ? null : (
              <div className="p-4 text-center space-y-4">
                <MessagesSquare aria-hidden="true" data-testid="inbox-empty-icon" className="mx-auto h-8 w-8 text-muted-foreground/60" />
                <p className="text-[13px] text-muted-foreground">
                  {query.trim()
                    ? (lang === "ar" ? `لا نتائج مطابقة لـ«${query.trim()}» في هذه القناة` : `No matches for "${query.trim()}" in this channel`)
                    : filter !== "all"
                      ? (lang === "ar" ? "لا محادثات في هذا التصنيف" : "No conversations in this filter")
                      : isAllChannels
                        ? (lang === "ar" ? "لا توجد محادثات بعد في أي قناة. لما عميل يبعتلك رسالة هتظهر هنا." : "No conversations in any channel yet. When a customer messages you, it will appear here.")
                        : t("inbox.noConversations")}
                </p>
                {(query.trim() || filter !== "all") && (
                  <button type="button" onClick={() => { setQuery(""); setFilter("all"); }} className="text-[12.5px] font-medium text-primary hover:underline">
                    {lang === "ar" ? "عرض كل المحادثات" : "Show all conversations"}
                  </button>
                )}
                {channelStatus && channels.some((ch) => !ch.connected) && !query.trim() && filter === "all" && (
                  <div data-testid="empty-connect-list" className="flex flex-wrap justify-center gap-2 pt-1 lg:hidden">
                    {channels.filter((ch) => !ch.connected && (isAllChannels || ch.id === activeChannel)).map((ch) => (
                      <Link key={ch.id} to={`/settings/channels/${ch.id}`} className="rounded-full border border-border px-3 py-1.5 text-[12px] font-medium text-primary hover:bg-surface">
                        {lang === "ar" ? `ربط ${ch.name}` : `Connect ${ch.name}`}
                      </Link>
                    ))}
                  </div>
                )}
              </div>
              )
            ) : visibleConversations.map((conversation) => (
              <button
                key={conversation.id}
                type="button"
                aria-pressed={current?.id === conversation.id}
                onClick={() => { selectConversation(conversation); setMobileChatOpen(true); }}
                className={cn(
                  "w-full flex border-b transition-colors",
                  isTelegram ? "min-h-[58px] gap-3 px-2 py-1.5" : isInstagram ? "min-h-[68px] gap-3 px-4 py-2" : "gap-3 px-3 py-2.5",
                  isWhatsApp ? "border-[#e9edef] hover:bg-[#f5f6f6]" : isTelegram ? "border-[#edf0f2] hover:bg-[#f4f7f9]" : isInstagram ? "border-transparent hover:bg-[#fafafa]" : isMessenger ? "border-[#e4e6eb] hover:bg-[#f2f2f2]" : "border-border/60 hover:bg-surface/60",
                  isWhatsApp || isTelegram || isInstagram || isMessenger ? (lang === "ar" ? "text-right" : "text-left") : "text-left",
                  current?.id === conversation.id && (isWhatsApp ? "bg-[#f0f2f5]" : isTelegram ? "bg-[#419fd9] text-white hover:bg-[#419fd9]" : isInstagram ? "bg-[#efefef]" : isMessenger ? "bg-[#e7f3ff]" : "bg-primary/5")
                )}
              >
                <div className="relative shrink-0">
                  {isInstagram ? (
                    <div className={cn("rounded-full p-[2px]", (conversation.hasStory || conversation.story?.available || conversation.story_available) ? "bg-[conic-gradient(from_45deg,#feda75,#fa7e1e,#d62976,#962fbf,#4f5bd5,#feda75)]" : "border border-[#dbdbdb]")}><ConversationAvatar conversation={conversation} className={cn("h-11 w-11 text-[13px]", (conversation.hasStory || conversation.story?.available || conversation.story_available) && "border-2 border-white")} /></div>
                  ) : isTelegram ? (
                    <ConversationAvatar conversation={conversation} className="h-10 w-10 text-[12px]" />
                  ) : isMessenger ? (
                    <ConversationAvatar conversation={conversation} className="h-11 w-11 text-[12px]" />
                  ) : (
                    <div className={cn("rounded-full grid place-items-center text-[12px] font-semibold text-white", isWhatsApp ? "h-12 w-12 text-[#54656f]" : "h-11 w-11")} style={{ background: conversation.color, color: isWhatsApp ? "#54656f" : channel === "webchat" ? "hsl(var(--primary-foreground))" : "#fff" }}>
                      {conversation.initials}
                    </div>
                  )}
                </div>
                {isMessenger ? <MessengerRowText conversation={conversation} lang={lang} /> : (
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-3">
                    <span dir={isWhatsApp || isTelegram || isMessenger ? "auto" : undefined} title={conversation.customer} className={cn("min-w-0 truncate", isWhatsApp ? "text-[14px] font-medium text-[#111b21]" : isTelegram ? "text-[14px] font-medium" : "text-[13px] font-medium")}>{conversation.customer}</span>
                    <span dir={isWhatsApp || isTelegram || isInstagram ? "ltr" : undefined} className={cn("shrink-0", isWhatsApp ? "text-[11px] text-[#667781]" : isTelegram ? current?.id === conversation.id ? "text-[11px] text-white/85" : "text-[11px] text-[#7f9db8]" : isInstagram ? "text-[10.5px] text-[#8e8e8e]" : "text-[11px] text-muted-foreground")}>{conversation.time}</span>
                  </div>
                  {isInstagram ? (
                    <div className="mt-0.5 flex min-w-0 items-center gap-3"><p dir="auto" className="min-w-0 flex-1 truncate text-[11.5px] text-[#8e8e8e]">{conversation.preview}</p>{conversation.unread > 0 && <span aria-label={lang === "ar" ? "رسائل غير مقروءة" : "Unread message"} className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#0095f6]" />}</div>
                  ) : isTelegram ? (
                    <div className="mt-0.5 flex min-w-0 items-center gap-3">
                      <p dir="auto" className={cn("min-w-0 flex-1 truncate text-[11.5px]", current?.id === conversation.id ? "text-white/90" : "text-[#7b8d9b]")}>{conversation.preview}</p>
                      {conversation.unread > 0 && <span className="min-w-5 rounded-full bg-[#2aabee] px-1.5 py-0.5 text-center text-[10px] font-semibold tabular-nums text-white">{conversation.unread > 99 ? "99+" : conversation.unread}</span>}
                    </div>
                  ) : <p dir={isWhatsApp || isMessenger ? "auto" : undefined} className={cn("truncate mt-0.5", isWhatsApp ? "text-[12px] text-[#667781]" : "text-[12px] text-muted-foreground")}>{conversation.preview}</p>}
                  {!isTelegram && !isInstagram && <div className="mt-1 flex items-center gap-3">
                    <span className={cn("px-1.5 py-0.5 text-[10px]", isWhatsApp ? "rounded-full bg-[#f0f2f5] text-[#667781]" : "rounded-md bg-surface text-muted-foreground")}>
                      {t(`inbox.status.${conversation.status}`)}
                    </span>
                    {isAllChannels && conversation.channel && (
                      <span data-testid="row-channel" className="rounded-md bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                        {channels.find((ch) => ch.id === conversation.channel)?.name || conversation.channel}
                      </span>
                    )}
                    {conversation.unread > 0 && (
                      <span className={cn("ml-auto text-[10px] font-semibold px-1.5 py-0.5 tabular-nums", isWhatsApp ? "min-w-5 rounded-full bg-[#25d366] text-center text-white" : isTelegram ? "min-w-5 rounded-full bg-[#2aabee] text-center text-white" : "rounded-md bg-primary text-primary-foreground")}>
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
        </div>

        {(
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
              isMessenger ? "border-[#e4e6eb] bg-white hover:bg-[#e7f3ff] focus-visible:bg-[#e7f3ff]" : isInstagram ? "border-[#dbdbdb] bg-white hover:bg-[#fff2f6] focus-visible:bg-[#fff2f6]" : isTelegram ? "border-[#e4e9ec] bg-white hover:bg-[#eff8fd] focus-visible:bg-[#eff8fd]" : "border-x-0 bg-[var(--wa-divider)] before:absolute before:inset-y-0 before:-inset-x-1.5 before:content-[''] hover:bg-[#00a884] focus-visible:bg-[#00a884]",
              isResizingChatList && (isMessenger ? "bg-[#e7f3ff]" : isInstagram ? "bg-[#fff2f6]" : isTelegram ? "bg-[#eff8fd]" : "bg-[var(--wa-bg-hover)]")
            )}
            onPointerDown={handleResizePointerDown}
            onPointerMove={handleResizePointerMove}
            onPointerUp={finishChatListResize}
            onPointerCancel={finishChatListResize}
            onLostPointerCapture={() => finishChatListResize()}
            onKeyDown={handleResizeKeyDown}
          >
            <span className={cn("absolute inset-y-0 left-1/2 w-px -translate-x-1/2 transition-colors", isMessenger ? "bg-[#e4e6eb] group-hover:bg-[#0084ff] group-focus-visible:bg-[#0084ff]" : isInstagram ? "bg-[#dbdbdb] group-hover:bg-[#d62976] group-focus-visible:bg-[#d62976]" : isTelegram ? "bg-[#e4e9ec] group-hover:bg-[#2aabee] group-focus-visible:bg-[#2aabee]" : "bg-[var(--wa-divider)] group-hover:bg-[#00a884] group-focus-visible:bg-[#00a884]")} />
            <span className={cn("absolute left-1/2 top-1/2 h-9 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full transition-colors", isMessenger ? "bg-[#c4c8ce] group-hover:bg-[#0084ff] group-focus-visible:bg-[#0084ff]" : isInstagram ? "bg-[#c4c8ce] group-hover:bg-[#d62976] group-focus-visible:bg-[#d62976]" : isTelegram ? "bg-[#c4c8ce] group-hover:bg-[#2aabee] group-focus-visible:bg-[#2aabee]" : "bg-[var(--wa-divider)] group-hover:bg-[#00a884] group-focus-visible:bg-[#00a884]")} />
          </div>
        )}

        {channelStatus && connectedCount === 0 && !loadingInbox ? (
          <div className="grid flex-1 place-items-center border border-border rounded-2xl border border-border bg-card shadow-card p-4 text-center">
            <div className="max-w-sm space-y-4">
              <h2 className="text-[16px] font-bold">{lang === "ar" ? "اربط أول قناة لاستقبال رسائل عملائك" : "Connect your first channel to receive customer messages"}</h2>
              <p className="text-[13px] leading-relaxed text-muted-foreground">
                {lang === "ar"
                  ? "واتساب، ماسنجر، إنستجرام، تيليجرام أو ويب شات — كل المحادثات هتظهر هنا في مكان واحد."
                  : "WhatsApp, Messenger, Instagram, Telegram or Web Chat — every conversation lands here in one place."}
              </p>
              <Link to="/settings/channels" className="inline-flex h-10 items-center rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90">
                {t("inbox.connectChannel", "Connect a channel")}
              </Link>
            </div>
          </div>
        ) : !current && !loadingInbox && visibleConversations.length === 0 ? (
          <div className="hidden place-items-center bg-card p-8 text-center lg:grid">
            <div className="max-w-sm space-y-3">
              <MessagesSquare aria-hidden="true" className="mx-auto h-10 w-10 text-muted-foreground/60" />
              <p className="text-[14px] font-medium">{lang === "ar" ? "لا توجد محادثات هنا بعد" : "No conversations here yet"}</p>
              <p className="text-[13px] leading-relaxed text-muted-foreground">
                {lang === "ar" ? "لما عميل يبعتلك رسالة على القناة دي هتظهر هنا وتقدر ترد عليه." : "When a customer messages you on this channel, it will appear here and you can reply."}
              </p>
              {channelStatus && channels.some((ch) => !ch.connected && (isAllChannels || ch.id === activeChannel)) && (
                <div className="flex flex-wrap justify-center gap-2 pt-1">
                  {channels.filter((ch) => !ch.connected && (isAllChannels || ch.id === activeChannel)).map((ch) => (
                    <Link key={ch.id} to={`/settings/channels/${ch.id}`} className="rounded-full border border-border px-3 py-1.5 text-[12px] font-medium text-primary hover:bg-surface">
                      {lang === "ar" ? `ربط ${ch.name}` : `Connect ${ch.name}`}
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
        <ChannelChat
          channel={channel}
          lang={lang}
          className={!mobileChatOpen ? "hidden lg:flex" : ""}
          onBack={() => setMobileChatOpen(false)}
          messengerThemeId={current ? messengerThemes[current.id] : undefined}
          onMessengerThemeChange={(themeId) => {
            if (!current) return;
            setMessengerThemes((previous) => ({ ...previous, [current.id]: themeId }));
          }}
          conversation={current}
          approval={pendingApproval}
          approvalCount={pendingApprovalCount}
          loadingMessages={loadingMessages}
          loadingOlderMessages={loadingOlderMessages}
          hasOlderMessages={Boolean(messageCursor)}
          onLoadOlderMessages={loadOlderMessages}
          messagesError={messagesError?.conversationId === current?.id && messagesError?.channelId === activeChannel ? messagesError.message : ""}
          onRetryMessages={() => setMessageRetryAttempt((attempt) => attempt + 1)}
          sending={sending}
          pendingDecision={pendingDecision}
          error={null}
          sendError={error || ""}
          t={t}
          onSend={handleSend}
          onReact={handleReact}
          onRetryMessage={handleRetryMessage}
          onListStateChange={changeListState}
          pinnedCount={isWhatsApp ? conversations.filter((row) => row.pinnedAt && !row.archivedAt).length : 0}
          onApprove={() => decideApproval(pendingApproval, "APPROVED")}
          onDecline={() => decideApproval(pendingApproval, "REJECTED")}
        />
        )}
      </div>
      </div>
      {!embedded && <aside className="z-10 flex min-h-0 min-w-0 flex-col items-center border-l border-border/80 bg-card" aria-label={t("inbox.title")}>
        <ChannelSwitcher
          channels={channels}
          active={activeChannel}
          unreadByChannel={unreadByChannel}
          onSelect={setActiveChannel}
        />
      </aside>}
      </div>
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
