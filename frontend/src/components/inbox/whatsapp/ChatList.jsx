import React, { useMemo, useState } from "react";
import ChatListRow from "./ChatListRow";
import { ArchiveIcon, BackIcon, SearchIcon } from "./icons";
import { tabCounts, visibleRows } from "./chatListState";
import { MAX_PINNED } from "./ChatListMenu";
import { cn } from "@/lib/utils";

const WORDS = {
  ar: { search: "ابحث في المحادثات", all: "الكل", unread: "غير مقروءة", waiting: "بانتظار الرد", approvals: "موافقات", mine: "المسندة إليّ", unassigned: "غير مسندة", archived: "المؤرشفة", back: "رجوع", empty: "لا توجد محادثات", emptyArchive: "لا توجد محادثات مؤرشفة", emptyUnread: "لا توجد محادثات غير مقروءة", emptyMine: "لا توجد محادثات مسندة إليك", emptyUnassigned: "لا توجد محادثات غير مسندة", noMatch: "لا نتائج مطابقة", tabs: "تصفية المحادثات" },
  en: { search: "Search conversations", all: "All", unread: "Unread", waiting: "Waiting", approvals: "Approvals", mine: "Mine", unassigned: "Unassigned", archived: "Archived", back: "Back", empty: "No conversations", emptyArchive: "No archived chats", emptyUnread: "No unread chats", emptyMine: "No conversations assigned to you", emptyUnassigned: "No unassigned conversations", noMatch: "No matching chats", tabs: "Filter chats" },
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
    <div dir={lang === "ar" ? "rtl" : "ltr"} className="wa-scope flex min-h-0 flex-1 flex-col bg-[var(--wa-bg-panel)]" data-testid="chat-list">
      <div className="space-y-3 border-b border-[color:var(--wa-divider)] px-3 pb-0 pt-3">
        {!archiveView && (
          <div className="flex h-9 items-center" data-testid="chat-list-header">
            <span dir="ltr" className="text-[22px] font-bold tracking-tight text-[color:var(--wa-text)]">WhatsApp</span>
          </div>
        )}
        {archiveView ? (
          <div className="flex items-center gap-3 pb-2">
            <button type="button" onClick={() => setArchiveView(false)} aria-label={w.back} className="grid h-8 w-8 place-items-center rounded-full text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
              <BackIcon size={20} className={lang === "ar" ? "rotate-180" : ""} />
            </button>
            <h2 className="text-[17px] font-semibold text-[color:var(--wa-text)]">{w.archived}</h2>
          </div>
        ) : null}
        <div className="relative">
          <SearchIcon size={16} className={cn("absolute top-1/2 -translate-y-1/2 text-[color:var(--wa-text-secondary)]", lang === "ar" ? "right-3" : "left-3")} />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            dir={lang === "ar" ? "rtl" : "ltr"}
            aria-label={w.search}
            placeholder={w.search}
            className={cn("h-11 w-full rounded-full border border-transparent bg-[var(--wa-bg-chip)] text-[15px] placeholder:text-[color:var(--wa-text-secondary)] focus:border-[color:var(--wa-green)] focus:outline-none", lang === "ar" ? "pr-9 pl-3 text-right" : "pl-9 pr-3")}
          />
        </div>
        {!archiveView && (
          <div role="tablist" aria-label={w.tabs} className="wa-pill-row -mx-3 flex flex-nowrap items-center gap-x-2 overflow-x-auto px-3 pb-2.5">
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
                  "whitespace-nowrap rounded-full border px-3 py-[11px] text-[13.5px] leading-[18px] sm:py-[5px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]",
                  tab === id
                    ? "border-[color:var(--wa-pill-active-rule)] font-medium text-[color:var(--wa-text)]"
                    : "border-[color:var(--wa-pill-rule)] text-[color:var(--wa-pill-text)] hover:bg-[var(--wa-bg-hover)]",
                )}
              >
                {w[id]}
                {id !== "all" && counts[id] > 0 && <span className="ms-1 tabular-nums">{counts[id]}</span>}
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
          <p data-testid="chat-list-empty" className="px-6 py-16 text-center text-[14px] leading-relaxed text-[color:var(--wa-text-secondary)]">{emptyText}</p>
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
