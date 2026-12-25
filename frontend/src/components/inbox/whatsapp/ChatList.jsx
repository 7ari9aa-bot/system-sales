import React, { useMemo, useRef, useState } from "react";
import ChatListRow from "./ChatListRow";
import { ArchiveIcon, BackIcon, DotsVerticalIcon, PlusIcon, SearchIcon } from "./icons";
import { tabCounts, visibleRows } from "./chatListState";
import { MAX_PINNED } from "./ChatListMenu";
import { cn } from "@/lib/utils";

const WORDS = {
  ar: { search: "ابحث أو ابدأ محادثة جديدة", chats: "المحادثات", newChat: "محادثة جديدة", listMenu: "قائمة المحادثات", all: "الكل", unread: "غير مقروءة", waiting: "بانتظار الرد", approvals: "موافقات", mine: "المسندة إليّ", unassigned: "غير مسندة", archived: "المؤرشفة", back: "رجوع", empty: "لا توجد محادثات", emptyArchive: "لا توجد محادثات مؤرشفة", emptyUnread: "لا توجد محادثات غير مقروءة", emptyMine: "لا توجد محادثات مسندة إليك", emptyUnassigned: "لا توجد محادثات غير مسندة", noMatch: "لا نتائج مطابقة", tabs: "تصفية المحادثات" },
  en: { search: "Search or start a new chat", chats: "Chats", newChat: "New chat", listMenu: "Chat list menu", all: "All", unread: "Unread", waiting: "Waiting", approvals: "Approvals", mine: "Mine", unassigned: "Unassigned", archived: "Archived", back: "Back", empty: "No conversations", emptyArchive: "No archived chats", emptyUnread: "No unread chats", emptyMine: "No conversations assigned to you", emptyUnassigned: "No unassigned conversations", noMatch: "No matching chats", tabs: "Filter chats" },
};

/**
 * The WhatsApp-style chat list: search, filter tabs, an Archived entry, pinned
 * chats on top. It owns only view state (tab, query, archive view); the rows and
 * every change come from the caller, which talks to the server.
 */
export default function ChatList({ rows, activeId, lang = "ar", onOpen, onChange, ConversationAvatar, footer, query: controlledQuery, onQueryChange, tab: controlledTab, onTabChange, serverCounts, currentUserId = null }) {
  const w = WORDS[lang] || WORDS.en;
  const [localTab, setLocalTab] = useState("all");
  const [localQuery, setLocalQuery] = useState("");
  const tab = controlledTab ?? localTab;
  const setTab = onTabChange ?? setLocalTab;
  const query = controlledQuery ?? localQuery;
  const setQuery = onQueryChange ?? setLocalQuery;
  const [archiveView, setArchiveView] = useState(false);
  const [listMenuOpen, setListMenuOpen] = useState(false);
  const searchRef = useRef(null);

  const localCounts = useMemo(() => tabCounts(rows, currentUserId), [rows, currentUserId]);
  // Server counts over the whole channel win when provided (B-05); the
  // archived count stays local (archived rows are loaded for this view).
  const counts = serverCounts
    ? { ...localCounts, all: serverCounts.total ?? localCounts.all, waiting: serverCounts.waiting ?? localCounts.waiting, approvals: serverCounts.approvals ?? localCounts.approvals, mine: serverCounts.mine ?? localCounts.mine, unassigned: serverCounts.unassigned ?? localCounts.unassigned }
    : localCounts;
  const shown = useMemo(() => visibleRows(rows, { tab: archiveView ? "all" : tab, query, archived: archiveView, currentUserId }), [rows, tab, query, archiveView, currentUserId]);
  const pinnedCount = useMemo(() => rows.filter((r) => r.pinnedAt && !r.archivedAt).length, [rows]);
  const tabs = ["all", "unread", "waiting", "approvals", "mine", "unassigned"];

  const emptyText = query.trim() ? w.noMatch : archiveView ? w.emptyArchive : tab === "unread" ? w.emptyUnread : tab === "mine" ? w.emptyMine : tab === "unassigned" ? w.emptyUnassigned : w.empty;

  return (
    <div className="wa-scope flex min-h-0 flex-1 flex-col bg-[var(--wa-bg-panel)]" data-testid="chat-list">
      <div className="space-y-4 border-b border-[color:var(--wa-divider)] px-3 pb-0 pt-3">
        {archiveView ? (
          <div className="flex items-center gap-3 pb-2">
            <button type="button" onClick={() => setArchiveView(false)} aria-label={w.back} className="grid h-8 w-8 place-items-center rounded-full text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
              <BackIcon size={20} className={lang === "ar" ? "rotate-180" : ""} />
            </button>
            <h2 className="text-[17px] font-semibold text-[color:var(--wa-text)]">{w.archived}</h2>
          </div>
        ) : (
          <div className="flex items-center gap-1 pb-1" data-testid="chat-list-header">
            <h2 className="flex-1 text-[22px] font-semibold text-[color:var(--wa-text)]">{w.chats}</h2>
            <div className="relative">
              <button type="button" data-testid="chat-list-menu-button" aria-label={w.listMenu} aria-haspopup="menu" aria-expanded={listMenuOpen} onClick={() => setListMenuOpen((v) => !v)} className="grid h-10 w-10 place-items-center rounded-full text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
                <DotsVerticalIcon size={20} />
              </button>
              {listMenuOpen && (
                <div role="menu" className="absolute end-0 top-full z-30 min-w-[210px] overflow-hidden rounded-xl bg-[var(--wa-bg-panel)] py-1.5 shadow-lg ring-1 ring-[var(--wa-divider)]">
                  <button type="button" role="menuitem" data-testid="list-menu-archived" onClick={() => { setListMenuOpen(false); setArchiveView(true); }} className="flex w-full items-center gap-3 px-4 py-2.5 text-start text-[14px] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
                    <ArchiveIcon size={18} className="text-[color:var(--wa-text-icon)]" />{w.archived}
                  </button>
                </div>
              )}
            </div>
            <button type="button" data-testid="new-chat" aria-label={w.newChat} title={w.newChat} onClick={() => searchRef.current?.focus()} className="grid h-10 w-10 place-items-center rounded-full bg-[var(--wa-green)] text-white hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
              <PlusIcon size={20} />
            </button>
          </div>
        )}
        <div className="relative">
          <SearchIcon size={16} className={cn("absolute top-1/2 -translate-y-1/2 text-[color:var(--wa-text-secondary)]", lang === "ar" ? "right-3" : "left-3")} />
          <input
            ref={searchRef}
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            dir={lang === "ar" ? "rtl" : "ltr"}
            aria-label={w.search}
            placeholder={w.search}
            className={cn("h-10 w-full rounded-lg lg:h-[35px] border border-[color:var(--wa-bg-input)] bg-[var(--wa-bg-input)] text-[15px] placeholder:text-[color:var(--wa-text-secondary)] focus:border-[color:var(--wa-green)] focus:outline-none", lang === "ar" ? "pr-9 pl-3 text-right" : "pl-9 pr-3")}
          />
        </div>
        {!archiveView && (
          <div role="tablist" dir={lang === "ar" ? "rtl" : "ltr"} aria-label={w.tabs} className="flex flex-nowrap items-center gap-1.5 overflow-x-auto pb-2.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" data-testid="chat-filters">
            {tabs.map((id) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={tab === id}
                data-testid={`tab-${id}`}
                data-pill={tab === id ? "active" : "idle"}
                onClick={() => setTab(id)}
                className={cn(
                  "shrink-0 whitespace-nowrap rounded-full border px-2.5 py-[11px] text-[13px] leading-[18px] sm:py-[5px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]",
                  tab === id
                    ? "border-[color:var(--wa-pill-active-rule)] font-medium text-[color:var(--wa-green-text)]"
                    : "border-[color:var(--wa-pill-rule)] text-[color:var(--wa-pill-text)] hover:bg-[var(--wa-bg-hover)]",
                )}
              >
                {w[id]}
                {id !== "all" && counts[id] > 0 && <bdi data-testid="filter-count" className="ms-1.5 rounded-full bg-[var(--wa-bg-hover)] px-1.5 py-px text-[12px] tabular-nums">{counts[id]}</bdi>}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="flex-1 overflow-y-auto scrollbar-thin" data-testid="chat-list-scroll">
        {!archiveView && counts.archived > 0 && !query.trim() && (
          <button type="button" data-testid="open-archive" onClick={() => setArchiveView(true)} className="flex w-full items-center gap-3 border-b border-[color:var(--wa-bg-chip)] px-5 py-3 text-start text-[14.5px] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[color:var(--wa-green)]">
            <ArchiveIcon size={20} className="text-[color:var(--wa-green)]" />
            <span className="flex-1">{w.archived}</span>
            <span className="text-[12.5px] tabular-nums text-[color:var(--wa-green)]">{counts.archived}</span>
          </button>
        )}
        {shown.length === 0 ? (
          <p className="px-4 py-10 text-center text-[13px] text-[color:var(--wa-text-secondary)]">{emptyText}</p>
        ) : (
          shown.map((row) => (
            <ChatListRow
              key={row.id}
              row={row}
              active={row.id === activeId}
              lang={lang}
              pinnedCount={pinnedCount}
              ConversationAvatar={ConversationAvatar}
              onOpen={() => onOpen(row)}
              onChange={(body) => onChange(row, body)}
            />
          ))
        )}
        {footer}
      </div>
    </div>
  );
}

export { MAX_PINNED };
