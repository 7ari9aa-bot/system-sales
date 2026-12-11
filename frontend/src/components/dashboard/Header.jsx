import React, { useState, useEffect, useCallback, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { Search, Bell, CircleHelp, Menu, BookOpen, Keyboard, LifeBuoy, Settings2 } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { accountPrimaryName } from "@/lib/accountDisplay";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import TokenIndicator from "@/components/dashboard/TokenIndicator";
import GlobalSearch from "@/components/dashboard/GlobalSearch";
import { useToast } from "@/components/ui/use-toast";
import { openNotificationStream } from "@/lib/notificationStream";
import { startNotificationPush } from "@/lib/realtimeNotifications";
import { startQuietRefresh, browserWorld } from "@/lib/quietRefresh";
import { useNotificationSounds } from "@/hooks/useNotificationSounds";
import { URGENT_KINDS, diffNewNotifications } from "@/lib/notificationSounds";
import { internalActionUrl } from "@/lib/notificationActionUrl";
import { groupNotifications } from "@/lib/notificationGrouping";
import { BidiText } from "@/lib/bidiText";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

// Only destinations that exist and match their label: docs opens the
// support page, shortcuts opens the list below (never general settings),
// and support opens the support form (mailto looked dead without a mail app).
export const HELP_ITEMS = [
  { id: "docs", to: "/support", icon: BookOpen },
  { id: "shortcuts", icon: Keyboard },
  { id: "support", to: "/support#contact", icon: LifeBuoy },
  { id: "settings", to: "/settings", icon: Settings2 },
];

// Only shortcuts the app really handles: Ctrl+, (Sidebar), ? (profile
// card), F2 (till confirm), Esc (dialogs), arrows on the voice circle,
// Enter to send.
const SHORTCUTS = [
  { keys: "Ctrl + ,", labelKey: "help.shortcuts.settings" },
  { keys: "?", labelKey: "help.shortcuts.list" },
  { keys: "F2", labelKey: "help.shortcuts.confirmSale" },
  { keys: "Enter", labelKey: "help.shortcuts.sendMessage" },
  { keys: "← ↑ ↓ →", labelKey: "help.shortcuts.moveCircle" },
  { keys: "Esc", labelKey: "help.shortcuts.closeDialog" },
];

function greeting(t) {
  const h = new Date().getHours();
  if (h < 12) return t("header.greeting.morning");
  if (h < 18) return t("header.greeting.afternoon");
  return t("header.greeting.evening");
}

export default function Header({ onMenu, menuOpen = false }) {
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { user } = useAuth();
  const { toast } = useToast();
  const sounds = useNotificationSounds();
  const [searchOpen, setSearchOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // إشعارات حقيقية من /notifications — live, not load-once.
  //
  // The bell used to load once on mount: a notification that landed while the
  // dashboard was open stayed invisible until a refresh. Now the dashboard
  // subscribes to the `notification.events` stream (the same SSE the realtime
  // router already publishes; the only consumer until now was Facebook
  // comments) and a quiet look every 60s stays as the backstop, so a dropped
  // stream costs a little delay and never a missing notification. A frame is
  // only a trigger — the bell re-reads its own rows, so it never trusts a
  // frame's content. The live reload reads fresh (plain `api`, not the 15s
  // cache) or the arrival would sit behind a stale cache entry.
  const [notifications, setNotifications] = useState(null);
  const [unreadCount, setUnreadCount] = useState(null);
  const [notificationError, setNotificationError] = useState("");
  const [updatingNotifications, setUpdatingNotifications] = useState(false);
  const [summary, setSummary] = useState(null);
  const [kindFilter, setKindFilter] = useState("all");
  // Rows the bell has already announced. The first load announces nothing —
  // old rows must not toast — and a row is announced once, even if the SSE
  // reload and the quiet look both see it.
  const prevRef = useRef(null);
  const loadSeqRef = useRef(0);
  const announceRef = useRef(() => {});

  // A kind the dictionaries do not know reads as a plain "notification",
  // never as its raw internal name (pos.sale on a tab, live 2026-12-08).
  const kindLabel = (kind) => t(`notifications.kind.${kind}`, t("notifications.kind.unknown"));

  // What one arrival does: toast it, play its channel's sound, and — for an
  // urgent kind with repeat on — replay the sound until it is read. The sound
  // itself decides about the master switch and quiet hours; the toast is
  // visual and always shows, the row having arrived either way.
  const announce = (notification) => {
    const title = (isAr && notification.title_ar) || notification.title || kindLabel(notification.kind);
    const description = (isAr && notification.body_ar) || notification.body || "";
    toast({
      title,
      ...(description ? { description } : {}),
      ...(internalActionUrl(notification.action_url)
        ? {
            action: (
              <button
                type="button"
                onClick={() => navigate(internalActionUrl(notification.action_url))}
                className="rounded-md border border-border px-2 py-1 text-[12px] font-medium hover:bg-surface"
              >
                {t("notifications.view", "View")}
              </button>
            ),
          }
        : {}),
    });
    sounds.playFor(notification);
    if (URGENT_KINDS.includes(notification.kind)) sounds.repeatFor(notification);
  };
  useEffect(() => {
    announceRef.current = announce;
  });

  const loadNotifications = useCallback(async ({ quiet = false } = {}) => {
    const seq = ++loadSeqRef.current;
    if (!quiet) setNotificationError("");
    // ONE counts snapshot: badge and tabs both read /summary. The old
    // parallel /unread-count read raced it, so badge and tab totals
    // could disagree within the same open (live 2026-12-11).
    const [listResult, summaryResult] = await Promise.allSettled([
      api("/notifications?limit=50"),
      api("/notifications/summary"),
    ]);
    if (seq !== loadSeqRef.current) return; // older load must not overwrite newer counters
    const errors = [];
    if (listResult.status === "fulfilled") {
      const rows = Array.isArray(listResult.value) ? listResult.value : [];
      const fresh = diffNewNotifications(prevRef.current, rows);
      prevRef.current = rows;
      setNotifications(rows);
      fresh.forEach((n) => announceRef.current(n));
    } else {
      // The server's error text is for logs, not the owner: live it read
      // "Check the notifications RLS policy or the notifications table schema."
      errors.push(t("notifications.loadError"));
    }
    if (summaryResult.status === "fulfilled") {
      setSummary(summaryResult.value);
      setUnreadCount(Number(summaryResult.value?.unread) || 0);
    } else {
      errors.push(t("notifications.loadError"));
    }
    setNotificationError([...new Set(errors)].join(" · "));
  }, [t]);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  // Live subscription. No EventSource (an old browser, a test without one):
  // the quiet look alone keeps the bell fresh, just slower.
  useEffect(() => {
    const look = () => loadNotifications({ quiet: true });
    if (typeof EventSource === "undefined") {
      return startQuietRefresh({ look, everyMs: 60_000, ...browserWorld() });
    }
    const stopPush = startNotificationPush({ onEvent: look, open: openNotificationStream, ...browserWorld() });
    const stopQuiet = startQuietRefresh({ look, everyMs: 60_000, ...browserWorld() });
    return () => {
      stopPush();
      stopQuiet();
    };
  }, [loadNotifications]);

  async function markAllNotificationsRead() {
    if (unreadCount == null || !unreadCount || updatingNotifications) return;
    setUpdatingNotifications(true);
    setNotificationError("");
    try {
      await api("/notifications/mark-all-read", { method: "POST" });
      const readAt = new Date().toISOString();
      setNotifications((rows) => (rows || []).map((item) => ({ ...item, read_at: item.read_at || readAt })));
      setUnreadCount(0);
      setSummary((s) => s ? { ...s, unread: 0, by_kind: (s.by_kind || []).map((e) => ({ ...e, unread: 0 })) } : s);
      sounds.stopAllRepeats();
    } catch {
      setNotificationError(t("notifications.updateError"));
    } finally {
      setUpdatingNotifications(false);
    }
  }

  async function openNotification(notification) {
    const ids = notification.ids || [notification.id];
    if (notification.unread ?? !notification.read_at) {
      try {
        const updated = await api(`/notifications/${notification.id}/read`, { method: "PATCH" });
        const rest = ids.filter((id) => id !== notification.id);
        if (rest.length) {
          await api("/notifications/mark-read", { method: "POST", body: { ids: rest } });
        }
        const idSet = new Set(ids);
        setNotifications((rows) => (rows || []).map((item) =>
          item.id === notification.id ? updated
            : idSet.has(item.id) ? { ...item, read_at: item.read_at || updated.read_at } : item));
        setUnreadCount((count) => count == null ? count : Math.max(0, count - ids.length));
        setSummary((s) => s ? { ...s, unread: Math.max(0, (s.unread || 0) - ids.length),
          by_kind: (s.by_kind || []).map((e) => e.kind === notification.kind ? { ...e, unread: Math.max(0, (e.unread || 0) - ids.length) } : e) } : s);
        sounds.stopRepeat(notification.id);
      } catch {
        setNotificationError(t("notifications.updateError"));
      }
    }
    const target = internalActionUrl(notification.action_url);
    if (target) navigate(target);
  }

  const visibleNotifications = (notifications || []).filter(
    (n) => kindFilter === "all" || n.kind === kindFilter,
  );
  // Same grouping as the full page: date bands + exact duplicates
  // collapsed with ×N (shared lib, never a bell-only variant).
  const notificationGroups = groupNotifications(visibleNotifications);

  // The greeting greets the STORE's dashboard: the brand name, never the
  // email local part the old fallback produced ("luna fihrist test ...").
  const displayName = accountPrimaryName(user);

  return (
    <header className="sticky top-0 z-20 bg-background border-b border-border">
      <div className="h-16 px-4 sm:px-6 flex items-center gap-3">
        <button
          onClick={onMenu}
          aria-label={t("nav.openMenu")}
          aria-expanded={menuOpen}
          aria-controls="main-sidebar"
          className="lg:hidden h-11 w-11 grid place-items-center rounded-lg hover:bg-surface text-muted-foreground"
        >
          <Menu className="h-5 w-5" />
        </button>

        {/* Search */}
        <div className="flex-1 max-w-md mx-auto lg:mx-4 hidden sm:block">
          <GlobalSearch />
        </div>

        <div className="flex items-center gap-3 ml-auto">
          <TokenIndicator />

          {/* Mobile search toggle */}
          <button
            onClick={() => setSearchOpen((v) => !v)}
            aria-label={t("nav.search")}
            aria-expanded={searchOpen}
            className="sm:hidden h-9 w-9 grid place-items-center rounded-lg border border-border hover:bg-surface text-muted-foreground"
          >
            <Search className="h-4 w-4" />
          </button>

          {/* Notifications */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label={unreadCount > 0 ? `${t("notifications.title")} (${unreadCount > 99 ? "99+" : unreadCount})` : t("notifications.title")}
                className="h-9 w-9 grid place-items-center rounded-lg hover:bg-surface text-muted-foreground relative cursor-pointer outline-none"
              >
                <Bell className="h-[18px] w-[18px]" />
                {unreadCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-4 h-4 px-1 rounded-full bg-primary text-primary-foreground text-[9px] leading-4 text-center">
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                )}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-72 rounded-xl border border-border bg-popover shadow-lg p-1.5 animate-fade-in">
              <div className="px-2.5 py-1.5 flex items-center justify-between">
                <span className="text-[13px] font-semibold">{t("notifications.title")}</span>
                <button
                  onClick={markAllNotificationsRead}
                  disabled={unreadCount == null || !unreadCount || updatingNotifications}
                  className="text-[11.5px] text-primary font-medium hover:underline disabled:opacity-50 disabled:no-underline"
                >
                  {updatingNotifications ? "…" : t("notifications.markAll")}
                </button>
              </div>
              {notificationError && (
                <div role="alert" className="mx-2.5 mb-1 flex items-center justify-between gap-3 rounded-md bg-destructive/10 px-2 py-1 text-[11px] text-destructive">
                  <span className="min-w-0">{notificationError}</span>
                  <button type="button" onClick={() => void loadNotifications()} className="shrink-0 font-medium underline">
                    {t("common.retry", "Retry")}
                  </button>
                </div>
              )}
              {/* Filter tabs (GET /notifications/summary): one tab per kind, labelled
                  with its unread count. */}
              {summary && (summary.by_kind || []).length > 0 && (
                <div className="mx-2.5 mb-1 flex flex-wrap gap-1" role="tablist" aria-label={t("notifications.title")}>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={kindFilter === "all"}
                    data-testid="notif-tab-all"
                    onClick={() => setKindFilter("all")}
                    className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", kindFilter === "all" ? "bg-primary text-primary-foreground" : "bg-surface text-muted-foreground hover:bg-surface/70")}
                  >
                    {t("notifications.tabs.all")} <bdi dir="ltr">({summary.total})</bdi>{summary.unread > 0 && summary.unread !== summary.total ? <span className="opacity-80"> · {summary.unread} {t("notifications.tabs.unread")}</span> : null}
                  </button>
                  {(summary.by_kind || []).map((entry) => (
                    <button
                      key={entry.kind}
                      type="button"
                      role="tab"
                      aria-selected={kindFilter === entry.kind}
                      data-testid={`notif-tab-${entry.kind}`}
                      onClick={() => setKindFilter(entry.kind)}
                      className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", kindFilter === entry.kind ? "bg-primary text-primary-foreground" : "bg-surface text-muted-foreground hover:bg-surface/70")}
                    >
                      {kindLabel(entry.kind)} <bdi dir="ltr">({entry.total})</bdi>
                    </button>
                  ))}
                </div>
              )}
              <div className="max-h-80 overflow-y-auto scrollbar-thin">
                {notifications == null ? (
                  <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">
                    {notificationError ? t("notifications.loadError", "Could not load notifications.") : t("common.loading", "Loading…")}
                  </div>
                ) : visibleNotifications.length === 0 ? (
                  <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">
                    {t("notifications.empty")}
                  </div>
                ) : (
                  notificationGroups.map((group) => (
                    <div key={group.id}>
                      <div className="px-2.5 pb-0.5 pt-1.5 text-[11px] font-semibold text-muted-foreground">
                        {t(`notifications.group.${group.id}`)}
                      </div>
                      {group.rows.map((n) => (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => openNotification(n)}
className={cn("w-full text-start flex gap-3 px-2.5 py-2 rounded-lg hover:bg-surface", n.unread && "bg-primary/5")}
                    >
                      <span className={cn("mt-1.5 h-1.5 w-1.5 rounded-full shrink-0", n.unread ? "bg-primary" : "bg-muted-foreground/40")} />
                      <div className="min-w-0">
                        {/* MEDIUM-4: the bell renders the Arabic copy when the
                            UI is Arabic and the row carries one; otherwise the
                            English copy — a row with no Arabic text still reads. */}
                        <div className="text-[12.5px] font-medium leading-snug">
                          <BidiText text={(isAr && n.title_ar) || n.title || kindLabel(n.kind)} />
                          {n.count > 1 && (
                            <span className="ms-1.5 rounded-full bg-muted px-1.5 py-px text-[11px] font-semibold tabular-nums" dir="ltr">×{n.count}</span>
                          )}
                        </div>
                        <div className="text-[11.5px] text-muted-foreground leading-snug"><BidiText text={(isAr && n.body_ar) || n.body} /></div>
                        {n.created_at && (
                          <time dir="auto" dateTime={n.created_at} className="text-[10.5px] tabular-nums text-muted-foreground/80">
                            {new Date(n.created_at).toLocaleTimeString(isAr ? "ar-EG-u-nu-latn" : "en", { hour: "numeric", minute: "2-digit" })}
                          </time>
                        )}
                      </div>
                    </button>
                      ))}
                    </div>
                  ))
                )}
              </div>
              <button
                type="button"
                data-testid="notif-view-all"
                onClick={() => navigate("/notifications")}
                className="mt-1 w-full rounded-lg border-t border-border px-2.5 py-2 text-center text-[12.5px] font-medium text-primary hover:bg-surface"
              >
                {t("notifications.viewAll")}
              </button>
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Help */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label={t("nav.help")}
                className="hidden sm:grid h-9 w-9 place-items-center rounded-lg hover:bg-surface text-muted-foreground cursor-pointer outline-none"
              >
                <CircleHelp className="h-[18px] w-[18px]" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56 rounded-xl border border-border bg-popover shadow-lg p-1.5 animate-fade-in">
              {HELP_ITEMS.map((h) => (
                <DropdownMenuItem
                  key={h.id}
                  onSelect={() => (h.id === "shortcuts" ? setShortcutsOpen(true) : h.href ? window.location.assign(h.href) : navigate(h.to))}
                  className="w-full flex items-center gap-3 px-2.5 py-1.5 rounded-lg text-[13px] hover:bg-surface cursor-pointer"
                >
                  <h.icon className="h-4 w-4 text-muted-foreground" />
                  {t(`help.${h.id}`)}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        {/* Greeting — far right */}
        <div dir={isAr ? "rtl" : "ltr"} className="hidden md:block w-[220px] min-w-0 shrink-0 text-right" data-testid="header-greeting">
          <div className="flex h-[22px] items-baseline gap-1.5 font-display text-[17px] font-semibold leading-tight whitespace-nowrap">
            {user ? (<><span>{greeting(t)}{displayName ? (isAr ? "،" : ",") : ""}</span>{displayName ? <bdi className="min-w-0 truncate">{displayName}</bdi> : null}</>)
              : <span aria-hidden="true" className="skeleton h-4 w-36 rounded-md" />}
          </div>
          <div className="text-[12px] text-muted-foreground leading-tight whitespace-nowrap truncate">
            {t("header.greetingUser")}
          </div>
        </div>
      </div>
      {searchOpen && (
        <div className="sm:hidden px-4 pb-3">
          <GlobalSearch autoFocus onPick={() => setSearchOpen(false)} />
        </div>
      )}
      <Dialog open={shortcutsOpen} onOpenChange={setShortcutsOpen}>
        <DialogContent className="max-w-sm" dir={isAr ? "rtl" : "ltr"}>
          <DialogHeader>
            <DialogTitle>{t("help.shortcuts.title")}</DialogTitle>
          </DialogHeader>
          <ul className="space-y-4">
            {SHORTCUTS.map((s) => (
              <li key={s.labelKey} className="flex items-center justify-between gap-3 text-[13px]">
                <span>{t(s.labelKey)}</span>
                <kbd dir="ltr" className="shrink-0 rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px]">
                  {s.keys}
                </kbd>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </header>
  );
}
