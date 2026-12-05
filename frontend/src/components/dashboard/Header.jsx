import React, { useState, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { Search, Bell, CircleHelp, Menu, BookOpen, LifeBuoy, Keyboard, Settings2 } from "lucide-react";
import { api, apiCached } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import TokenIndicator from "@/components/dashboard/TokenIndicator";
import GlobalSearch from "@/components/dashboard/GlobalSearch";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

const HELP_ITEMS = [
  { id: "docs", to: "/settings", icon: BookOpen },
  { id: "shortcuts", to: "/settings", icon: Keyboard },
  { id: "support", to: "/settings/security", icon: LifeBuoy },
  { id: "settings", to: "/settings", icon: Settings2 },
];

function greeting(t) {
  const h = new Date().getHours();
  if (h < 12) return t("header.greeting.morning");
  if (h < 18) return t("header.greeting.afternoon");
  return t("header.greeting.evening");
}

export default function Header({ onMenu }) {
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { user } = useAuth();
  const [searchOpen, setSearchOpen] = useState(false);

  // إشعارات حقيقية من /notifications
  const [notifications, setNotifications] = useState(null);
  const [unreadCount, setUnreadCount] = useState(null);
  const [notificationError, setNotificationError] = useState("");
  const [updatingNotifications, setUpdatingNotifications] = useState(false);
  const loadNotifications = useCallback(async () => {
    setNotificationError("");
    const [listResult, countResult] = await Promise.allSettled([
      apiCached("/notifications?limit=50", { ttlMs: 15_000 }),
      apiCached("/notifications/unread-count", { ttlMs: 15_000 }),
    ]);
    const errors = [];
    if (listResult.status === "fulfilled") {
      setNotifications(Array.isArray(listResult.value) ? listResult.value : []);
    } else {
      errors.push(listResult.reason?.message || "Could not load notifications");
    }
    if (countResult.status === "fulfilled") {
      setUnreadCount(Number(countResult.value?.count) || 0);
    } else {
      errors.push(countResult.reason?.message || "Could not load unread count");
    }
    setNotificationError(errors.join(" · "));
  }, []);

  useEffect(() => {
    void loadNotifications();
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
    } catch (error) {
      setNotificationError(error?.message || "Unable to update notifications");
    } finally {
      setUpdatingNotifications(false);
    }
  }

  async function openNotification(notification) {
    if (!notification.read_at) {
      try {
        const updated = await api(`/notifications/${notification.id}/read`, { method: "PATCH" });
        setNotifications((rows) => (rows || []).map((item) => item.id === notification.id ? updated : item));
        setUnreadCount((count) => count == null ? count : Math.max(0, count - 1));
      } catch (error) {
        setNotificationError(error?.message || "Unable to update notification");
      }
    }
    if (notification.action_url) navigate(notification.action_url);
  }

  const displayName = user?.full_name || user?.email?.split("@")[0]?.replace(/[._-]+/g, " ").trim() || "";

  return (
    <header className="sticky top-0 z-20 bg-background/80 backdrop-blur-md border-b border-border">
      <div className="h-16 px-4 sm:px-6 flex items-center gap-3">
        <button
          onClick={onMenu}
          aria-label={t("nav.openMenu")}
          className="lg:hidden h-9 w-9 grid place-items-center rounded-lg hover:bg-surface text-muted-foreground"
        >
          <Menu className="h-5 w-5" />
        </button>

        {/* Search */}
        <div className="flex-1 max-w-md mx-auto lg:mx-4 hidden sm:block">
          <GlobalSearch />
        </div>

        <div className="flex items-center gap-2 ml-auto">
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
                <div role="alert" className="mx-2.5 mb-1 flex items-center justify-between gap-2 rounded-md bg-destructive/10 px-2 py-1 text-[11px] text-destructive">
                  <span className="min-w-0">{notificationError}</span>
                  <button type="button" onClick={() => void loadNotifications()} className="shrink-0 font-medium underline">
                    {t("common.retry", "Retry")}
                  </button>
                </div>
              )}
              <div className="max-h-80 overflow-y-auto scrollbar-thin">
                {notifications == null ? (
                  <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">
                    {notificationError ? t("notifications.loadError", "Could not load notifications.") : t("common.loading", "Loading…")}
                  </div>
                ) : notifications.length === 0 ? (
                  <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">
                    {t("notifications.empty")}
                  </div>
                ) : (
                  (notifications || []).map((n) => (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => openNotification(n)}
                      className={cn("w-full text-left flex gap-2.5 px-2.5 py-2 rounded-lg hover:bg-surface", n.read_at == null && "bg-primary/5")}
                    >
                      <span className={cn("mt-1.5 h-1.5 w-1.5 rounded-full shrink-0", n.read_at == null ? "bg-primary" : "bg-muted-foreground/40")} />
                      <div className="min-w-0">
                        {/* MEDIUM-4: the bell renders the Arabic copy when the
                            UI is Arabic and the row carries one; otherwise the
                            English copy — a row with no Arabic text still reads. */}
                        <div className="text-[12.5px] font-medium leading-snug">{(isAr && n.title_ar) || n.title || n.kind}</div>
                        <div className="text-[11.5px] text-muted-foreground leading-snug">{(isAr && n.body_ar) || n.body}</div>
                      </div>
                    </button>
                  ))
                )}
              </div>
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
                  key={h.to}
                  onSelect={() => navigate(h.to)}
                  className="w-full flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg text-[13px] hover:bg-surface cursor-pointer"
                >
                  <h.icon className="h-4 w-4 text-muted-foreground" />
                  {t(`help.${h.id}`)}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        {/* Greeting — far right */}
        <div className="hidden md:block shrink-0 w-[210px] text-right">
          <div className="font-display text-[17px] font-semibold leading-tight whitespace-nowrap truncate">
            {greeting(t)}{displayName ? `, ${displayName}` : ""}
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
    </header>
  );
}
