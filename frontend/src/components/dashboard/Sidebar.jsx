import React from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  LayoutDashboard,
  Inbox,
  Users,
  Sparkles,
  BarChart3,
  Globe,
  Lock,
  LogOut,
  PanelLeft,
  Settings,
  ShieldCheck,
  Camera,
  ChevronDown,
  Loader2,
} from "lucide-react";
import { isNavItemActive, toCashierNav } from "@/cashier/components/layout/navItems";
import { useI18n, useT } from "@/lib/i18n";
import { useTheme } from "@/lib/themeContext";
import { cn } from "@/lib/utils";
import { prefetchHandlers } from "@/lib/routePrefetch";
import { useAuth } from "@/lib/AuthContext";
import { accountPrimaryName } from "@/lib/accountDisplay";
import Logo from "@/components/dashboard/Logo";
import AppSwitcher from "@/components/dashboard/AppSwitcher";
import AccountAvatar from "@/components/dashboard/AccountAvatar";
import useSidebarBadges from "@/hooks/useSidebarBadges";
import useAvatarUpload from "@/hooks/useAvatarUpload";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Sidebar scroll after navigation (Luna live finding 8, speed round 2).
 *  The shell stays mounted across dashboard routes, so a scroll made to
 *  reach a low item persisted after navigating — hiding the top items even
 *  when the new page's item sits at the top; and a remount (back from
 *  /settings, which has its own layout) reset the nav to 0 with a low
 *  active item out of view. Nothing reconciled scrollTop with the active
 *  item. The rule: preserve the owner's scroll while the active item is
 *  visible; if it is hidden above and fits in the first screenful, return
 *  to 0 so the top items show; otherwise scroll the minimum that reveals
 *  it (16px of breathing room). Returns null for "leave it alone". Pure,
 *  so the geometry is testable without a DOM. */
export function resolveSidebarScrollTop({ scrollTop, clientHeight, itemTop, itemHeight }) {
  if (!clientHeight || itemTop == null) return null;
  const itemBottom = itemTop + (itemHeight ?? 0);
  if (itemTop >= scrollTop && itemBottom <= scrollTop + clientHeight) return null;
  if (itemTop < scrollTop) {
    return itemBottom <= clientHeight ? 0 : Math.max(0, itemTop - 16);
  }
  return Math.max(0, itemBottom - clientHeight + 16);
}

/** The nav scroll the owner left, kept across a shell remount (e.g. back
 *  from /settings) for this page load only — a position, never state. */
let savedNavScrollTop = 0;

export default function Sidebar({ open, onClose, collapsed = false, onToggleCollapse }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const t = useT();
  const { lang, setLang } = useI18n();
  const { theme, setTheme } = useTheme();
  const { user, logout } = useAuth();
  const [loggingOut, setLoggingOut] = React.useState(false);
  const [logoutError, setLogoutError] = React.useState("");
  // the picture is the same write the profile page makes, so it is the same code
  const avatar = useAvatarUpload();

  const navRef = React.useRef(null);
  const navRestoredRef = React.useRef(false);

  // Reconcile the nav scroll with the active item on mount and on every
  // route change (see resolveSidebarScrollTop). Runs after render, so an
  // active item's expanded children are already measured. The owner's own
  // scrolling is never fought: while the active item is visible this is a
  // no-op, and onScroll only records the position for a later remount.
  React.useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    if (!navRestoredRef.current) {
      navRestoredRef.current = true;
      if (savedNavScrollTop > 0) nav.scrollTop = savedNavScrollTop;
    }
    const activeLinks = nav.querySelectorAll('[aria-current="page"]');
    const active = activeLinks[activeLinks.length - 1];
    if (!active) return;
    const navRect = nav.getBoundingClientRect();
    const itemRect = active.getBoundingClientRect();
    const target = resolveSidebarScrollTop({
      scrollTop: nav.scrollTop,
      clientHeight: nav.clientHeight,
      itemTop: itemRect.top - navRect.top + nav.scrollTop,
      itemHeight: itemRect.height,
    });
    if (target != null) nav.scrollTop = target;
    savedNavScrollTop = nav.scrollTop;
  }, [pathname]);

  // Shortcut Ctrl+, to open Settings
  React.useEffect(() => {
    function handleKeyDown(event) {
      if ((event.ctrlKey || event.metaKey) && event.key === ",") {
        event.preventDefault();
        navigate("/settings");
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [navigate]);

  // شارات حقيقية: غير المقروء من read model السيرفر، والمخزون من النطاقين.
  // Badges-only read (useSidebarBadges): useSalesStats here pulled the
  // full dashboard analytics + previous window onto every page.
  const { unread, stockIssues } = useSidebarBadges();

  // The pill shows the STORE/brand name, never the email: the account menu
  // is the store's, and the email only appears as the secondary line inside
  // the opened menu. Fallback: person's name, then the email local part.
  const displayName = accountPrimaryName(user) || "—";
  const userEmail = user?.email || "—";

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError("");
    try {
      await logout();
      onClose?.();
      navigate("/login", { replace: true });
    } catch {
      setLogoutError(t("settings.layout.signOutFailed", "تعذّر تسجيل الخروج — جرّب تاني."));
    } finally {
      setLoggingOut(false);
    }
  }

  const NAV = [
    { section: t("nav.workspace"), items: [{ to: "/dashboard", label: t("nav.home"), icon: LayoutDashboard, end: true }] },
    {
      section: t("nav.engage"),
      items: [
        { to: "/inbox", also: ["/instagram", "/facebook"], label: t("nav.inbox"), icon: Inbox, badge: unread },
        { to: "/customers", label: t("nav.customers"), icon: Users },
        // No «القنوات» entry here (HAMED, 2026-12-08): channel connection
        // is a settings page (/settings/channels, reached from Settings),
        // and the main sidebar must not duplicate a settings page. The
        // daily operational surface is الرسائل (/inbox) above.
      ],
    },
    ...toCashierNav().map((group) => ({
      section: t(group.titleKey, group.title),
      items: group.items.map((item) => ({
        ...item,
        // Cashier items carry an Arabic label + a dictionary key; the key
        // wins so English mode does not leave the whole nav in Arabic.
        label: item.labelKey ? t(item.labelKey, item.label) : item.label,
        children: (item.children || []).map((child) => ({
          ...child,
          label: child.labelKey ? t(child.labelKey, child.label) : child.label,
        })),
        badge: item.to === "/cashier/inventory" ? stockIssues : item.badge,
      })),
    })),
    {
      section: t("nav.grow"),
      items: [
        { to: "/sales-assistant", label: t("nav.salesAssistant"), icon: Sparkles },
        { to: "/analytics", label: t("nav.analytics"), icon: BarChart3 },
        ...(user?.is_platform_admin
          ? [{ to: "/owner", label: t("nav.ownerConsole"), icon: ShieldCheck }]
          : []),
        { to: "/website", label: t("nav.website"), icon: Globe },
      ],
    },
  ];

  const allTopLevelItems = React.useMemo(() => {
    return NAV.flatMap((g) => g.items);
  }, [NAV]);

  return (
    <>
      {/* Mobile overlay */}
      {open && (
        <div
          className="fixed inset-0 z-30 bg-foreground/20 backdrop-blur-sm lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        id="main-sidebar"
        className={cn(
          "fixed z-40 inset-y-0 left-0 bg-sidebar border-r border-sidebar-border flex flex-col transition-all duration-300 lg:translate-x-0 lg:visible",
          open ? "translate-x-0 w-[248px]" : "-translate-x-full max-lg:invisible w-[248px]",
          collapsed ? "lg:translate-x-0 lg:w-[68px]" : "lg:w-[248px]"
        )}
      >
        {/* Brand and desktop sidebar toggle */}
        <div className={cn("h-16 flex items-center border-b border-sidebar-border shrink-0", collapsed ? "justify-between px-5 lg:justify-start lg:gap-1 lg:px-1.5" : "gap-2.5 px-5")}>
          <div className={cn("flex items-center min-w-0", collapsed ? "gap-0 lg:gap-1" : "gap-2.5")}>
            <Logo size={collapsed ? 24 : 28} />
            <div className={cn("min-w-0", collapsed && "lg:hidden")}>
              <div className="font-display font-bold text-[15px] leading-6 tracking-wide text-foreground whitespace-nowrap truncate">{t("app.name")}</div>
              <div className="text-[11px] leading-4 text-muted-foreground tracking-wide uppercase whitespace-nowrap truncate">{t("app.tagline")}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={onToggleCollapse}
            title={collapsed ? t("sidebar.expand") : t("sidebar.collapse")}
            aria-label={collapsed ? t("sidebar.expand") : t("sidebar.collapse")}
            className={cn("hidden lg:grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-sidebar-border hover:bg-sidebar-accent text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", collapsed ? "h-7 w-7" : "ml-auto")}
          >
            <PanelLeft className={cn("h-[18px] w-[18px] transition-transform", collapsed && "rotate-180")} />
          </button>
        </div>

        {/* Nav */}
        {/* The shell stays on the left in both languages (the middle-direction
            design), but the nav itself reads in the UI language: in Arabic the
            icon sits at the inline start — the right — with the label after it,
            instead of icon-left/text-left inside an Arabic screen (finding 15). */}
        {/* overflow-anchor-none: expanding the active item's children (or a
            late badge) must not let the browser's scroll anchoring shift
            the nav and hide the top items — the effect above owns scroll. */}
        <nav
          ref={navRef}
          data-testid="sidebar-nav"
          dir={lang === "ar" ? "rtl" : "ltr"}
          onScroll={(event) => { savedNavScrollTop = event.currentTarget.scrollTop; }}
          className={cn("flex-1 overflow-y-auto [overflow-anchor:none] scrollbar-thin py-4 space-y-6", collapsed ? "px-3 lg:px-2" : "px-3")}
        >
          {NAV.map((group) => (
            <div key={group.section} className={collapsed ? "space-y-1" : undefined}>
              <div className={cn("px-3 mb-1.5 py-0.5 text-[10.5px] font-semibold leading-5 tracking-[0.06em] uppercase text-muted-foreground/80 whitespace-nowrap truncate text-start", collapsed && "lg:hidden")}>
                {group.section}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const active = isNavItemActive(item, pathname, allTopLevelItems);
                  const Icon = item.icon;
                  return (
                    <React.Fragment key={item.to}>
                      <Link
                        to={item.to}
                        {...prefetchHandlers(item.to)}
                        onClick={onClose}
                        title={collapsed ? item.label : undefined}
                        aria-label={item.badge ? `${item.label} (${item.badge})` : item.label}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "group flex items-center rounded-lg text-[13.5px] font-medium transition-colors",
                          collapsed ? "relative gap-3 px-3 py-2 lg:justify-center lg:gap-0 lg:px-0 lg:py-2.5" : "gap-3 px-3 py-2",
                          active
                            ? "bg-primary/10 text-primary"
                            : "text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                        )}
                      >
                        <Icon className={cn("h-[17px] w-[17px] shrink-0", active ? "text-primary" : "text-muted-foreground group-hover:text-foreground")} />
                        <span className={cn("flex-1 min-w-0 truncate text-start", collapsed && "lg:hidden")}>{item.label}</span>
                        {item.locked ? (
                          <Lock className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground", collapsed && "lg:absolute lg:top-1 lg:right-1 lg:h-2.5 lg:w-2.5")} aria-label={t("website.locked")} />
                        ) : null}
                        {item.badge ? (
                          <>
                            <span className={cn("text-[11px] font-semibold px-1.5 py-0.5 rounded-md bg-pill text-pill-foreground tabular-nums", collapsed && "lg:hidden")}>
                              {item.badge}
                            </span>
                            {collapsed ? <span aria-hidden="true" className="absolute top-0 right-0 hidden h-1.5 w-1.5 rounded-full bg-primary lg:block" /> : null}
                          </>
                        ) : null}
                      </Link>
                      {item.children && active ? (
                        <div className={cn("ms-5 mt-0.5 mb-1 space-y-0.5 border-s border-sidebar-border ps-2", collapsed && "lg:hidden")}>
                          {item.children.map((child) => {
                            const childActive = pathname === child.to;
                            const ChildIcon = child.icon;
                            return (
                              <Link
                                key={child.to}
                                to={child.to}
                                {...prefetchHandlers(child.to)}
                                onClick={onClose}
                                aria-current={childActive ? "page" : undefined}
                                className={cn(
                                  "group flex items-center gap-3 rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors",
                                  childActive
                                    ? "bg-primary/10 font-semibold text-primary"
                                    : "text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                                )}
                              >
                                <ChildIcon className={cn("h-[17px] w-[17px] shrink-0", childActive ? "text-primary" : "text-muted-foreground group-hover:text-foreground")} />
                                <span className="flex-1 min-w-0 truncate text-start">{child.label}</span>
                              </Link>
                            );
                          })}
                        </div>
                      ) : null}
                    </React.Fragment>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* Account menu — the controls this product really has. */}
        <div className="border-t border-sidebar-border p-2.5">
          {logoutError ? <p role="alert" className="px-2 pb-2 text-[12px] text-destructive">{logoutError}</p> : null}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                title={collapsed ? displayName : undefined}
                aria-label={t("account.menu")}
                className={cn(
                  "flex w-full items-center rounded-xl transition-all cursor-pointer select-none",
                  collapsed ? "gap-2.5 px-2.5 py-2 hover:bg-sidebar-accent border border-sidebar-border/60 bg-sidebar/50 lg:justify-center lg:p-1.5 lg:border-0 lg:bg-transparent" : "gap-2.5 px-2.5 py-2 hover:bg-sidebar-accent border border-sidebar-border/60 bg-sidebar/50"
                )}
              >
                <AccountAvatar user={user} />
                {(
                  <>
                    <div className={cn("flex-1 min-w-0 text-start", collapsed && "lg:hidden")}>
                      <div className="text-[12.5px] font-semibold text-foreground truncate" dir="auto">{displayName}</div>
                    </div>
                    <ChevronDown className={cn("h-4 w-4 shrink-0 text-muted-foreground", collapsed && "lg:hidden")} aria-hidden="true" />
                  </>
                )}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              side={collapsed ? "right" : "top"}
              align="start"
              sideOffset={10}
              className="max-h-[calc(100dvh-6rem)] w-72 overflow-y-auto rounded-2xl border border-border bg-card p-3 shadow-2xl text-foreground animate-in fade-in-50 zoom-in-95"
            >
              {/* Identity — the account's own values, never a placeholder */}
              <div className="flex items-center gap-2.5 px-1 py-1">
                <AccountAvatar user={user} size="md" />
                <div className="min-w-0">
                  <div className="text-[13px] font-semibold text-foreground truncate" dir="auto">{displayName}</div>
                  <div className="text-[11.5px] text-muted-foreground truncate" dir="ltr">{userEmail}</div>
                </div>
              </div>

              {/* App switching lives in the profile card (HAMED,
                  2026-12-08) — no standalone pill in the sidebar body.
                  One click, never a logout, «+ new app» preserved. */}
              <AppSwitcher onNavigate={onClose} />

              {/* Profile picture — an action, so it is a menu item */}
              <DropdownMenuSeparator className="my-2" />
              <DropdownMenuItem
                disabled={avatar.busy}
                onSelect={(event) => { event.preventDefault(); avatar.pick(); }}
                className="gap-2.5 text-[13px]"
              >
                {avatar.busy
                  ? <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-hidden="true" />
                  : <Camera className="h-4 w-4 text-muted-foreground" aria-hidden="true" />}
                <span>{t(user?.avatar_url ? "account.avatar.change" : "account.avatar.add")}</span>
              </DropdownMenuItem>
              {user?.avatar_url && (
                <DropdownMenuItem
                  disabled={avatar.busy}
                  onSelect={(event) => { event.preventDefault(); if (window.confirm(t("rd.account.avatar.removeConfirm", "تشيل صورة الحساب؟"))) void avatar.remove(); }}
                  className="gap-2.5 text-[13px]"
                >
                  <span className="h-4 w-4" aria-hidden="true" />
                  <span>{t("account.avatar.remove")}</span>
                </DropdownMenuItem>
              )}
              <input
                ref={avatar.inputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                aria-label={t("account.avatar.pick")}
                className="sr-only"
                onChange={avatar.upload}
              />
              {avatar.error && <p role="alert" className="mt-1.5 px-2 text-[11.5px] text-destructive">{avatar.error}</p>}
              {avatar.notice && <p role="status" className="mt-1.5 px-2 text-[11.5px] text-muted-foreground">{avatar.notice}</p>}

              <DropdownMenuSeparator className="my-1.5" />

              <DropdownMenuItem onSelect={() => { onClose?.(); navigate("/settings"); }} className="gap-2.5 text-[13px]">
                <Settings className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <span>{t("nav.settings")}</span>
                <kbd className="ms-auto text-[10px] text-muted-foreground/80 font-mono tracking-wider">Ctrl+,</kbd>
              </DropdownMenuItem>

              {/* Theme and language are choices, so they are radio groups */}
              <div className="mt-1.5 px-2 pb-0.5 text-[11px] text-muted-foreground">{t("appearance.theme")}</div>
              <DropdownMenuRadioGroup value={theme} onValueChange={setTheme} aria-label={t("appearance.theme")}>
                {["system", "light", "dark"].map((option) => (
                  <DropdownMenuRadioItem
                    key={option}
                    value={option}
                    onSelect={(event) => event.preventDefault()}
                    className="py-1 text-[12.5px]"
                  >
                    {t(`appearance.theme.${option}`)}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>

              <div className="mt-1.5 px-2 pb-0.5 text-[11px] text-muted-foreground">{t("appearance.language")}</div>
              <DropdownMenuRadioGroup value={lang} onValueChange={setLang} aria-label={t("appearance.language")}>
                {["ar", "en"].map((option) => (
                  <DropdownMenuRadioItem
                    key={option}
                    value={option}
                    onSelect={(event) => event.preventDefault()}
                    className="py-1 text-[12.5px]"
                  >
                    {t(`appearance.language.${option}`)}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>

              <DropdownMenuSeparator className="my-1.5" />

              <DropdownMenuItem
                disabled={loggingOut}
                onSelect={(event) => { event.preventDefault(); void handleLogout(); }}
                className="gap-2.5 text-[13px] text-destructive focus:bg-destructive/10 focus:text-destructive"
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                <span>{t(loggingOut ? "account.signingOut" : "account.signOut")}</span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>
    </>
  );
}
