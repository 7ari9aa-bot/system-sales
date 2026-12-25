import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import ChatListRow from "./ChatListRow";
import { ArchiveIcon, BackIcon, DotsVerticalIcon, PlusIcon, SearchIcon } from "./icons";
import { tabCounts, visibleRows } from "./chatListState";
import { MAX_PINNED } from "./ChatListMenu";
import { cn } from "@/lib/utils";

const useIsoLayoutEffect = typeof window !== "undefined" ? useLayoutEffect : useEffect;

const WORDS = {
  ar: { search: "ابحث أو ابدأ محادثة جديدة", chats: "المحادثات", newChat: "محادثة جديدة", listMenu: "قائمة المحادثات", all: "الكل", unread: "غير مقروءة", waiting: "بانتظار الرد", approvals: "موافقات", mine: "المسندة إليّ", unassigned: "غير مسندة", archived: "المؤرشفة", back: "رجوع", empty: "لا توجد محادثات", emptyArchive: "لا توجد محادثات مؤرشفة", emptyUnread: "لا توجد محادثات غير مقروءة", emptyMine: "لا توجد محادثات مسندة إليك", emptyUnassigned: "لا توجد محادثات غير مسندة", noMatch: "لا نتائج مطابقة", tabs: "تصفية المحادثات", moreFilters: "فلاتر أخرى", phone: "رقم الهاتف بالكود الدولي", name: "الاسم (اختياري)", start: "بدء المحادثة", starting: "جارٍ البدء…", newHint: "ابحث في محادثاتك أو ابدأ برقم جديد. أول رسالة خارج نافذة 24 ساعة تكون قالبًا معتمدًا.", startFailed: "تعذّر بدء المحادثة" },
  en: { search: "Search or start a new chat", chats: "Chats", newChat: "New chat", listMenu: "Chat list menu", all: "All", unread: "Unread", waiting: "Waiting", approvals: "Approvals", mine: "Mine", unassigned: "Unassigned", archived: "Archived", back: "Back", empty: "No conversations", emptyArchive: "No archived chats", emptyUnread: "No unread chats", emptyMine: "No conversations assigned to you", emptyUnassigned: "No unassigned conversations", noMatch: "No matching chats", tabs: "Filter chats", moreFilters: "More filters", phone: "Phone with country code", name: "Name (optional)", start: "Start chat", starting: "Starting…", newHint: "Search your chats or start with a new number. The first message outside the 24-hour window is an approved template.", startFailed: "Could not start the chat" },
};

/**
 * The WhatsApp-style chat list: search, filter tabs, an Archived entry, pinned
 * chats on top. It owns only view state (tab, query, archive view); the rows and
 * every change come from the caller, which talks to the server.
 */
export default function ChatList({ rows, activeId, lang = "ar", onOpen, onChange, ConversationAvatar, footer, query: controlledQuery, onQueryChange, tab: controlledTab, onTabChange, serverCounts, currentUserId = null, onStartChat }) {
  const w = WORDS[lang] || WORDS.en;
  const [localTab, setLocalTab] = useState("all");
  const [localQuery, setLocalQuery] = useState("");
  const tab = controlledTab ?? localTab;
  const setTab = onTabChange ?? setLocalTab;
  const query = controlledQuery ?? localQuery;
  const setQuery = onQueryChange ?? setLocalQuery;
  const [archiveView, setArchiveView] = useState(false);
  const [listMenuOpen, setListMenuOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [newPhone, setNewPhone] = useState("");
  const [newName, setNewName] = useState("");
  const [newBusy, setNewBusy] = useState(false);
  const [newError, setNewError] = useState("");
  const searchRef = useRef(null);
  // WhatsApp desktop behaviour: the filter row reveals as many pills as
  // the (flexible) list width fits in one row; the rest overflow into
  // the dropdown. Measured from real pill widths, never wrapped/clipped.
  const filterRowRef = useRef(null);
  const measureRef = useRef(null);
  const moreButtonRef = useRef(null);
  const moreMenuRef = useRef(null);
  const [morePos, setMorePos] = useState(null);
  const [visibleFilters, setVisibleFilters] = useState(2);
  const FILTER_ORDER = ["all", "unread", "waiting", "approvals", "mine", "unassigned"];

  const localCounts = useMemo(() => tabCounts(rows, currentUserId), [rows, currentUserId]);
  // Server counts over the whole channel win when provided (B-05); the
  // archived count stays local (archived rows are loaded for this view).
  const counts = serverCounts
    ? { ...localCounts, all: serverCounts.total ?? localCounts.all, unread: serverCounts.unread_chats ?? localCounts.unread, waiting: serverCounts.waiting ?? localCounts.waiting, approvals: serverCounts.approvals ?? localCounts.approvals, mine: serverCounts.mine ?? localCounts.mine, unassigned: serverCounts.unassigned ?? localCounts.unassigned }
    : localCounts;
  const shown = useMemo(() => visibleRows(rows, { tab: archiveView ? "all" : tab, query, archived: archiveView, currentUserId }), [rows, tab, query, archiveView, currentUserId]);
  const pinnedCount = useMemo(() => rows.filter((r) => r.pinnedAt && !r.archivedAt).length, [rows]);

  useEffect(() => {
    const row = filterRowRef.current;
    const measure = measureRef.current;
    if (!row || !measure || typeof ResizeObserver === "undefined") return undefined;
    const fit = () => {
      const available = row.clientWidth;
      const widths = [...measure.children].map((el) => el.getBoundingClientRect().width);
      const moreWidth = widths[FILTER_ORDER.length] || 0;
      const gap = 6;
      let used = 0;
      let count = 0;
      for (let i = 0; i < FILTER_ORDER.length; i += 1) {
        const need = widths[i] + (count ? gap : 0);
        const reserve = i < FILTER_ORDER.length - 1 ? gap + moreWidth : 0;
        if (count >= 2 && used + need + reserve > available) break;
        used += need;
        count += 1;
      }
      setVisibleFilters(Math.max(2, count));
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(row);
    return () => observer.disconnect();
    // Counts change pill widths (digits), so refit when they change.
  }, [counts.all, counts.unread, counts.waiting, counts.approvals, counts.mine, counts.unassigned, lang, tab]);

  // The overflow menu is portalled to <body> (live failure after PR #558):
  // it used to render inside the filter row, whose overflow-hidden (needed
  // so pills never wrap/clip) clipped the whole menu below the row — it
  // expanded in the DOM yet was never seen. Fixed positioning anchored to
  // the button, like ContextMenuPortal, escapes every clipping ancestor.
  useIsoLayoutEffect(() => {
    if (!moreOpen) { setMorePos(null); return undefined; }
    const place = () => {
      const btn = moreButtonRef.current;
      const menu = moreMenuRef.current;
      if (!btn || !menu) return;
      const r = btn.getBoundingClientRect();
      const width = menu.offsetWidth || 210;
      const height = menu.offsetHeight || 0;
      const wanted = lang === "ar" ? r.right - width : r.left;
      const left = Math.max(8, Math.min(wanted, window.innerWidth - width - 8));
      const below = r.bottom + 6;
      const top = below + height > window.innerHeight - 8 && r.top - height - 6 >= 8
        ? r.top - height - 6
        : below;
      setMorePos({ left, top });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [moreOpen, lang, visibleFilters]);

  useEffect(() => {
    if (!moreOpen) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); setMoreOpen(false); moreButtonRef.current?.focus({ preventScroll: true }); } };
    const onDown = (e) => {
      if (moreMenuRef.current?.contains(e.target) || moreButtonRef.current?.contains(e.target)) return;
      setMoreOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onDown, true);
    };
  }, [moreOpen]);

  // Widening the list until every pill fits leaves nothing to overflow.
  useEffect(() => {
    if (visibleFilters >= FILTER_ORDER.length) setMoreOpen(false);
  }, [visibleFilters]);

  const emptyText = query.trim() ? w.noMatch : archiveView ? w.emptyArchive : tab === "unread" ? w.emptyUnread : tab === "mine" ? w.emptyMine : tab === "unassigned" ? w.emptyUnassigned : w.empty;

  return (
    <div className="wa-scope relative flex min-h-0 flex-1 flex-col bg-[var(--wa-bg-panel)]" data-testid="chat-list">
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
                <div role="menu" className="inbox-menu-in absolute end-0 top-full z-30 min-w-[210px] overflow-hidden rounded-xl bg-[var(--wa-bg-panel)] py-1.5 shadow-lg ring-1 ring-[var(--wa-divider)]">
                  <button type="button" role="menuitem" data-testid="list-menu-archived" onClick={() => { setListMenuOpen(false); setArchiveView(true); }} className="flex w-full items-center gap-3 px-4 py-2.5 text-start text-[14px] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none">
                    <ArchiveIcon size={18} className="text-[color:var(--wa-text-icon)]" />{w.archived}
                  </button>
                </div>
              )}
            </div>
            {onStartChat && (
            <button type="button" data-testid="new-chat" aria-label={w.newChat} title={w.newChat} onClick={() => { setNewOpen(true); setNewError(""); }} className="grid h-10 w-10 place-items-center rounded-full bg-[var(--wa-green)] text-white hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
              <PlusIcon size={20} />
            </button>
            )}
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
          <div ref={filterRowRef} role="tablist" dir={lang === "ar" ? "rtl" : "ltr"} aria-label={w.tabs} className="relative flex flex-nowrap items-center gap-1.5 overflow-hidden pb-2" data-testid="chat-filters">
            {FILTER_ORDER.slice(0, visibleFilters).map((id) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id} data-testid={`tab-${id}`} data-pill={tab === id ? "active" : "idle"} onClick={() => setTab(id)}
                className={cn("inbox-pill shrink-0 whitespace-nowrap rounded-full border px-3 py-1 text-[13px] leading-[18px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]",
                  tab === id ? "border-[color:var(--wa-pill-active-rule)] bg-[var(--wa-pill-active-bg,var(--wa-bg-hover))] font-medium text-[color:var(--wa-green-text)]" : "border-[color:var(--wa-pill-rule)] text-[color:var(--wa-pill-text)] hover:bg-[var(--wa-bg-hover)]")}>
                {w[id]}
                <bdi data-testid={`filter-count-${id}`} className="ms-1.5 tabular-nums">{counts[id] ?? 0}</bdi>
              </button>
            ))}
            {visibleFilters < FILTER_ORDER.length && (
            <button type="button" ref={moreButtonRef} data-testid="tab-more" aria-haspopup="menu" aria-expanded={moreOpen} aria-label={w.moreFilters} onClick={() => setMoreOpen((v) => !v)}
              className={cn("inbox-pill flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-3 py-1 text-[13px] leading-[18px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]",
                FILTER_ORDER.slice(visibleFilters).includes(tab) ? "border-[color:var(--wa-pill-active-rule)] bg-[var(--wa-pill-active-bg,var(--wa-bg-hover))] font-medium text-[color:var(--wa-green-text)]" : "border-[color:var(--wa-pill-rule)] text-[color:var(--wa-pill-text)] hover:bg-[var(--wa-bg-hover)]")}>
              {FILTER_ORDER.slice(visibleFilters).includes(tab) ? w[tab] : w.moreFilters}
              {FILTER_ORDER.slice(visibleFilters).includes(tab) && <bdi data-testid={`filter-count-${tab}`} className="tabular-nums">{counts[tab] ?? 0}</bdi>}
              <span aria-hidden="true" className={cn("text-[10px] transition-transform duration-200", moreOpen && "rotate-180")}>▾</span>
            </button>
            )}
            {moreOpen && typeof document !== "undefined" && createPortal(
              <div ref={moreMenuRef} role="menu" aria-label={w.moreFilters} dir={lang === "ar" ? "rtl" : "ltr"} data-testid="tab-more-menu"
                style={morePos
                  ? { position: "fixed", left: morePos.left, top: morePos.top, zIndex: 90 }
                  : { position: "fixed", left: 0, top: 0, zIndex: 90, visibility: "hidden" }}
                className="wa-scope inbox-menu-in min-w-[210px] overflow-hidden rounded-xl bg-[var(--wa-bg-panel)] py-1.5 shadow-lg ring-1 ring-[var(--wa-divider)]">
                {FILTER_ORDER.slice(visibleFilters).map((id) => (
                  <button key={id} type="button" role="menuitemradio" aria-checked={tab === id} data-testid={`tab-${id}`} onClick={() => { setTab(id); setMoreOpen(false); }}
                    className={cn("flex w-full items-center gap-3 px-4 py-2.5 text-start text-[14px] transition-colors duration-150 hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:bg-[var(--wa-bg-hover)] active:scale-[.99]", tab === id ? "font-semibold text-[color:var(--wa-green-text)]" : "text-[color:var(--wa-text)]")}>
                    <span className="flex-1">{w[id]}</span>
                    <bdi data-testid={`filter-count-${id}`} className="rounded-full bg-[var(--wa-bg-hover)] px-1.5 py-px text-[12px] tabular-nums">{counts[id] ?? 0}</bdi>
                  </button>
                ))}
              </div>,
              document.body,
            )}
            <div ref={measureRef} aria-hidden="true" className="pointer-events-none invisible absolute flex flex-nowrap items-center gap-1.5">
              {FILTER_ORDER.map((id) => (
                <span key={id} className="shrink-0 whitespace-nowrap rounded-full border px-3 py-1 text-[13px] leading-[18px]">{w[id]}<bdi className="ms-1.5 tabular-nums">{counts[id] ?? 0}</bdi></span>
              ))}
              <span className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-3 py-1 text-[13px] leading-[18px]">{w.moreFilters}<span className="text-[10px]">▾</span></span>
            </div>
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
      {newOpen && onStartChat && (
        <div data-testid="new-chat-panel" dir={lang === "ar" ? "rtl" : "ltr"} className="absolute inset-0 z-40 flex flex-col bg-[var(--wa-bg-panel)]">
          <div className="flex items-center gap-3 border-b border-[color:var(--wa-divider)] px-3 py-3">
            <button type="button" onClick={() => setNewOpen(false)} aria-label={w.back} className="grid h-8 w-8 place-items-center rounded-full text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)]">
              <BackIcon size={20} className={lang === "ar" ? "rotate-180" : ""} />
            </button>
            <h2 className="text-[17px] font-semibold text-[color:var(--wa-text)]">{w.newChat}</h2>
          </div>
          <form className="space-y-3 p-4" onSubmit={async (e) => { e.preventDefault(); if (newBusy) return; setNewBusy(true); setNewError(""); try { await onStartChat({ phone: newPhone.trim(), name: newName.trim() }); setNewOpen(false); setNewPhone(""); setNewName(""); } catch (err) { setNewError(err?.message || w.startFailed); } finally { setNewBusy(false); } }}>
            <p className="text-[13px] leading-5 text-[color:var(--wa-text-secondary)]">{w.newHint}</p>
            <input data-testid="new-chat-phone" dir="ltr" inputMode="tel" required value={newPhone} onChange={(e) => setNewPhone(e.target.value)} placeholder={w.phone} aria-label={w.phone} className="h-11 w-full rounded-lg border border-[color:var(--wa-bg-input)] bg-[var(--wa-bg-input)] px-3 text-[15px] focus:border-[color:var(--wa-green)] focus:outline-none" />
            <input data-testid="new-chat-name" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder={w.name} aria-label={w.name} className="h-11 w-full rounded-lg border border-[color:var(--wa-bg-input)] bg-[var(--wa-bg-input)] px-3 text-[15px] focus:border-[color:var(--wa-green)] focus:outline-none" />
            {newError && <p role="alert" className="text-[13px] text-[color:var(--wa-danger-text,#b3261e)]">{newError}</p>}
            <button type="submit" data-testid="new-chat-start" disabled={newBusy || newPhone.replace(/\D/g, "").length < 7} className="h-11 w-full rounded-full bg-[var(--wa-green)] text-[15px] font-semibold text-white disabled:opacity-50">{newBusy ? w.starting : w.start}</button>
          </form>
          <div className="min-h-0 flex-1 overflow-y-auto scrollbar-thin">
            {rows.filter((r) => !r.archivedAt).slice(0, 30).map((row) => (
              <ChatListRow key={row.id} row={row} active={row.id === activeId} lang={lang} pinnedCount={pinnedCount} ConversationAvatar={ConversationAvatar} onOpen={() => { setNewOpen(false); onOpen(row); }} onChange={(body) => onChange(row, body)} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export { MAX_PINNED };
