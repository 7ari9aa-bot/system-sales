import React from "react";
import { bm, useBmLang } from "../i18n";
import { Archive, ArchiveRestore, MessageSquarePlus, Pencil, Search, X } from "lucide-react";
import { groupRecents, threadTitle } from "./chatModel";

/**
 * «الأخيرة» — real server threads only, grouped اليوم / أمس / قبل
 * هكذا, with search and archive. Exported separately so the shell sidebar
 * can own this list; BrandMarketingChat renders it as its own column /
 * mobile drawer when the shell does not.
 */
export default function RecentsList({
  threads,
  archivedThreads,
  activeId,
  search,
  onSearchChange,
  searching,
  onNew,
  onSelect,
  onArchive,
  onRestore,
  showArchived,
  onToggleArchived,
  loading,
  onRename,
  showHeaderActions = true,
}) {
  const lang = useBmLang();
  const [renamingId, setRenamingId] = React.useState(null);
  const [renameDraft, setRenameDraft] = React.useState("");
  const groups = groupRecents(threads || [], undefined, lang);
  const isSearching = Boolean(search?.trim());

  const row = (thread, archived) => {
    const active = thread.id === activeId;
    return (
      <li key={thread.id} className="group relative">
        <button
          type="button"
          onClick={() => onSelect(thread)}
          aria-current={active ? "true" : undefined}
          data-testid="bm-recent-thread"
          className={`flex min-h-11 w-full items-center rounded-xl px-3 py-2 text-start text-sm transition-colors focus-visible:outline-2 ${
            active
              ? "bg-surface font-semibold text-foreground"
              : "text-foreground/85 hover:bg-surface"
          } ${archived ? "opacity-70" : ""}`}
        >
          <span dir="auto" className="min-w-0 flex-1 truncate">
            {threadTitle(thread, lang)}
          </span>
        </button>
        {renamingId === thread.id ? (
          <form
            className="absolute inset-x-1 top-1/2 flex -translate-y-1/2 gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              const title = renameDraft.trim();
              setRenamingId(null);
              if (title && title !== threadTitle(thread, lang)) onRename?.(thread, title);
            }}
          >
            <input
              autoFocus
              value={renameDraft}
              onChange={(e) => setRenameDraft(e.target.value)}
              onKeyDown={(e) => e.key === "Escape" && setRenamingId(null)}
              aria-label={bm(lang, "اسم المحادثة الجديد", "New conversation name")}
              data-testid="bm-thread-rename-input"
              dir="auto"
              className="min-h-10 min-w-0 flex-1 rounded-lg border border-border bg-card px-2 text-sm text-foreground outline-none"
            />
            <button type="submit" className="min-h-10 shrink-0 rounded-lg border border-border bg-card px-2 text-xs font-semibold">
{bm(lang, "حفظ", "Save")}
</button>
          </form>
        ) : null}
        {onRename && renamingId !== thread.id ? (
          <button
            type="button"
            onClick={() => { setRenamingId(thread.id); setRenameDraft(threadTitle(thread, lang)); }}
            aria-label={bm(lang, `تغيير اسم محادثة ${threadTitle(thread, lang)}`, `Rename conversation ${threadTitle(thread, lang)}`)}
            title={bm(lang, "تغيير الاسم", "Rename")}
            data-testid="bm-thread-rename"
            className="absolute end-10 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-lg text-muted-foreground opacity-0 transition-opacity hover:bg-background hover:text-foreground focus-visible:opacity-100 focus-visible:outline-2 group-hover:opacity-100 max-lg:opacity-60"
          >
            <Pencil className="h-4 w-4" aria-hidden="true" />
          </button>
        ) : null}
        <button
          type="button"
          onClick={() => (archived ? onRestore(thread) : onArchive(thread))}
          aria-label={archived ? bm(lang, `استرجاع محادثة ${threadTitle(thread, lang)}`, `Restore conversation ${threadTitle(thread, lang)}`) : bm(lang, `أرشف محادثة ${threadTitle(thread, lang)}`, `Archive conversation ${threadTitle(thread, lang)}`)}
          title={archived ? bm(lang, "استرجاع من الأرشيف", "Restore from archive") : bm(lang, "أرشف", "Archive")}
          data-testid={archived ? "bm-thread-restore" : "bm-thread-archive"}
          className="absolute end-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-lg text-muted-foreground opacity-0 transition-opacity hover:bg-background hover:text-foreground focus-visible:opacity-100 focus-visible:outline-2 group-hover:opacity-100 max-lg:opacity-60"
        >
          {archived ? (
            <ArchiveRestore className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Archive className="h-4 w-4" aria-hidden="true" />
          )}
        </button>
      </li>
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="bm-recents">
      {showHeaderActions ? (
      <div className="shrink-0 space-y-2 p-3 pb-2">
        <button
          type="button"
          onClick={onNew}
          data-testid="bm-new-chat"
          className="flex min-h-11 w-full items-center gap-2.5 rounded-xl border border-border bg-card px-3 py-2.5 text-sm font-semibold text-foreground shadow-sm transition-colors hover:bg-surface focus-visible:outline-2"
        >
          <MessageSquarePlus className="h-4.5 w-4.5 shrink-0" aria-hidden="true" />
{bm(lang, "محادثة جديدة", "New conversation")}
</button>
        <div className="relative">
          <Search
            className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <input
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder={bm(lang, "ابحث في محادثاتك…", "Search your conversations…")}
            aria-label={bm(lang, "بحث في محادثات التسويق", "Search marketing conversations")}
            data-testid="bm-thread-search"
            dir="auto"
            className="min-h-11 w-full rounded-xl border border-border bg-card py-2 pe-10 ps-9 text-sm text-foreground outline-none placeholder:text-muted-foreground focus:border-foreground/40"
          />
          {search ? (
            <button
              type="button"
              onClick={() => onSearchChange("")}
              aria-label={bm(lang, "مسح البحث", "Clear search")}
              className="absolute end-1.5 top-1/2 grid h-8 w-8 -translate-y-1/2 place-items-center rounded-lg text-muted-foreground hover:bg-surface hover:text-foreground focus-visible:outline-2"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>
      </div>
      ) : null}

      {/* Bottom padding clears the floating voice orb so recents and
          the archive toggle can scroll fully above it. */}
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-28">
        {loading ? (
          <p className="px-2 py-6 text-center text-sm text-muted-foreground">{bm(lang, "جارٍ تحميل محادثاتك…", "Loading your conversations…")}</p>
        ) : groups.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm leading-6 text-muted-foreground">
            {isSearching
              ? bm(lang, "لا توجد محادثات مطابقة لبحثك.", "No conversations match your search.")
              : bm(lang, "لا توجد محادثات بعد — ابدأ أول محادثة من الأسفل.", "No conversations yet — start the first one below.")}
          </p>
        ) : (
          groups.map((group) => (
            <div key={group.id} className="pt-2">
              <h3 className="px-3 pb-1 text-[11px] font-semibold text-muted-foreground">
                {isSearching ? bm(lang, "نتائج البحث", "Search results") : group.label}
              </h3>
              <ul className="space-y-0.5">{group.threads.map((thread) => row(thread, false))}</ul>
            </div>
          ))
        )}
        {searching ? (
          <p className="px-2 py-2 text-center text-xs text-muted-foreground" role="status">
{bm(lang, "جارٍ البحث…", "Searching…")}
</p>
        ) : null}

        {!isSearching ? (
          <div className="pt-3">
            <button
              type="button"
              onClick={onToggleArchived}
              aria-expanded={showArchived}
              data-testid="bm-archived-toggle"
              className="flex min-h-11 w-full items-center gap-2 rounded-xl px-3 py-2 text-start text-sm text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2"
            >
              <Archive className="h-4 w-4 shrink-0" aria-hidden="true" />
{bm(lang, "المؤرشفة", "Archived")}
</button>
            {showArchived ? (
              (archivedThreads || []).length === 0 ? (
                <p className="px-3 py-2 text-xs leading-5 text-muted-foreground">
{bm(lang, "لا توجد محادثات مؤرشفة.", "No archived conversations.")}
</p>
              ) : (
                <ul className="space-y-0.5">
                  {archivedThreads.map((thread) => row(thread, true))}
                </ul>
              )
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
