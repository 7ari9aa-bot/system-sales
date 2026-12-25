import React from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  LayoutDashboard,
  Inbox,
  Users,
  ClipboardList,
  Sparkles,
  BarChart3,
  Globe,
  Megaphone,
  Lock,
  PanelLeft,
  ShieldCheck,
} from "lucide-react";
import { isNavItemActive, toCashierNav } from "@/cashier/components/layout/navItems";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { prefetchHandlers } from "@/lib/routePrefetch";
import { useAuth } from "@/lib/AuthContext";
import Logo from "@/components/dashboard/Logo";
import ProfileCard from "@/components/dashboard/ProfileCard";
import VoiceOrbDock from "@/voice/VoiceOrbDock";
import useSidebarBadges from "@/hooks/useSidebarBadges";
import useApplicationPlanGate from "@/hooks/useApplicationPlanGate";
import { BRAND_MARKETING_APPLICATION } from "@/lib/planGate";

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

/** Which nav edges hide more items (live review 2026-12-15: the nav is
 *  ~1178px of items in a ~627px slice at 1366x768, an item sat cut in
 *  half at the bottom edge, and the thin border-coloured scrollbar said
 *  nothing — the sidebar read as clipped). A fade at an edge means more
 *  nav is hidden past it; no fade means that edge is the real end.
 *  Pure, so the geometry is testable without a DOM. The 1px tolerance
 *  absorbs fractional scroll heights at scaled displays. */
export function resolveSidebarScrollAffordance({ scrollTop, clientHeight, scrollHeight }) {
  if (!clientHeight || !scrollHeight || scrollHeight <= clientHeight + 1) {
    return { up: false, down: false };
  }
  return {
    up: scrollTop > 1,
    down: scrollTop + clientHeight < scrollHeight - 1,
  };
}

/** The nav scroll the owner left, kept across a shell remount (e.g. back
 *  from /settings) for this page load only — a position, never state. */
let savedNavScrollTop = 0;

export default function Sidebar({ open, onClose, collapsed = false, onToggleCollapse }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useI18n();
  const { user, activeApp } = useAuth();

  const navRef = React.useRef(null);
  const navRestoredRef = React.useRef(false);
  // Edge fades for the clipped-looking nav (see
  // resolveSidebarScrollAffordance): refreshed on scroll, on route
  // change (the effect below), on resize and on collapse toggling.
  const [navFade, setNavFade] = React.useState({ up: false, down: false });
  const refreshNavFade = React.useCallback(() => {
    const nav = navRef.current;
    if (!nav) return;
    setNavFade((prev) => {
      const next = resolveSidebarScrollAffordance(nav);
      return prev.up === next.up && prev.down === next.down ? prev : next;
    });
  }, []);
  React.useEffect(() => {
    refreshNavFade();
    window.addEventListener("resize", refreshNavFade);
    return () => window.removeEventListener("resize", refreshNavFade);
  }, [refreshNavFade, collapsed]);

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
    if (!active) { refreshNavFade(); return; }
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
    refreshNavFade();
  }, [pathname, refreshNavFade]);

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

  // Brand Marketing plan gate (HAMED): apparel shops below the plan that
  // includes growth.marketing see the entry locked with that plan's name
  // and colour, and clicking it goes to the plans page — never to a 403.
  // Non-apparel shops never see the entry and never trigger this read.
  const apparel = activeApp?.vertical === "apparel";
  const marketingGate = useApplicationPlanGate({
    enabled: apparel,
    cacheKey: activeApp?.workspace_id || activeApp?.tenant_id || activeApp?.id,
    applicationKey: BRAND_MARKETING_APPLICATION,
    locale: lang,
  });
  const marketingItem = marketingGate.locked
    ? {
        to: marketingGate.billingUrl,
        also: ["/brand-marketing"],
        end: true,
        label: t("nav.brandMarketing", "تسويق البراند"),
        icon: Megaphone,
        locked: true,
        planLabel: marketingGate.label,
        planColor: marketingGate.color,
        planCode: marketingGate.requiredPlan?.code,
        testId: "sidebar-brand-marketing-locked",
      }
    : {
        to: "/brand-marketing",
        label: t("nav.brandMarketing", "تسويق البراند"),
        icon: Megaphone,
        testId: "sidebar-brand-marketing",
      };

  const NAV = [
    { section: t("nav.workspace"), items: [{ to: "/dashboard", label: t("nav.home"), icon: LayoutDashboard, end: true }] },
    {
      section: t("nav.engage"),
      items: [
        { to: "/inbox", also: ["/instagram", "/facebook"], label: t("nav.inbox"), icon: Inbox, badge: unread },
        { to: "/customers", label: t("nav.customers"), icon: Users },
        // Apparel order queue («يحتاج إجراء») — apparel-only in this
        // rollout, like Brand Marketing below; other verticals keep the
        // cashier sales log and never see a queue they do not use.
        ...(apparel
          ? [{ to: "/orders", label: t("nav.orders", "الطلبات"), icon: ClipboardList, testId: "sidebar-orders" }]
          : []),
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
        // Brand Marketing is apparel-only in this rollout (HAMED):
        // non-apparel shops never see the entry; the API 404s for them too.
        ...(apparel ? [marketingItem] : []),
        { to: "/analytics", label: t("nav.analytics"), icon: BarChart3 },
        { to: "/website", label: t("nav.website"), icon: Globe },
        ...(user?.is_platform_admin
          ? [{ to: "/owner", label: t("nav.ownerConsole"), icon: ShieldCheck }]
          : []),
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
          "fixed z-40 inset-y-0 left-0 bg-sidebar border-r border-sidebar-border flex flex-col transition-[width,transform] duration-300 lg:translate-x-0 lg:visible",
          open ? "translate-x-0 w-[248px]" : "-translate-x-full max-lg:invisible w-[248px]",
          collapsed ? "lg:translate-x-0 lg:w-[68px]" : "lg:w-[248px]"
        )}
      >
        {/* Brand and desktop sidebar toggle */}
        <div dir="ltr" className={cn("h-16 flex items-center border-b border-sidebar-border shrink-0", collapsed ? "justify-between px-5 lg:justify-start lg:gap-1 lg:px-1.5" : "gap-3 px-5")}>
          <div className={cn("flex items-center min-w-0", collapsed ? "gap-0 lg:gap-1" : "gap-3")}>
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
        <div className="relative flex min-h-0 flex-1 flex-col">
        <nav
          ref={navRef}
          data-testid="sidebar-nav"
          dir={lang === "ar" ? "rtl" : "ltr"}
          onScroll={(event) => { savedNavScrollTop = event.currentTarget.scrollTop; refreshNavFade(); }}
          className={cn("min-h-0 flex-1 overflow-y-auto overflow-x-hidden [overflow-anchor:none] [scrollbar-gutter:stable] scrollbar-thin [scrollbar-color:hsl(var(--muted-foreground)/0.45)_transparent] py-3 pb-4 space-y-3", collapsed ? "px-3 lg:px-2" : "px-3")}
        >
          {NAV.map((group) => (
            <div key={group.section} className={collapsed ? "space-y-1" : undefined}>
              <div className={cn("px-3 mb-1.5 py-0.5 text-[10.5px] font-semibold leading-5 tracking-[0.06em] uppercase text-muted-foreground/80 whitespace-nowrap truncate text-start", collapsed && "lg:hidden")}>
                {group.section}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  // A plan-locked entry links to /settings/plans but is
                  // "current" only on its own (locked) deep link.
                  const active = item.planLabel
                    ? pathname === "/brand-marketing" ||
                      pathname.startsWith("/brand-marketing/")
                    : isNavItemActive(item, pathname, allTopLevelItems);
                  const Icon = item.icon;
                  return (
                    <React.Fragment key={item.testId || item.to}>
                      <Link
                        to={item.to}
                        {...prefetchHandlers(item.to)}
                        onClick={onClose}
                        data-testid={item.testId}
                        data-plan-locked={item.locked && item.planCode ? item.planCode : undefined}
                        title={collapsed ? (item.planLabel ? `${item.label} — ${item.planLabel}` : item.label) : undefined}
                        aria-label={item.planLabel ? `${item.label} — ${t("channels.planLocked", "متاح في خطة {plan}").replace("{plan}", item.planLabel)}` : item.badge ? `${item.label} (${item.badge})` : item.label}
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
                        <span title={item.label} className={cn("flex-1 min-w-0 truncate text-start", collapsed && "lg:hidden")}>{item.label}</span>
                        {item.planLabel ? (
                          <span
                            data-testid="sidebar-brand-marketing-plan"
                            className={cn("shrink-0 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-semibold", collapsed && "lg:hidden")}
                            style={item.planColor ? { backgroundColor: item.planColor.bg, color: item.planColor.fg, borderColor: item.planColor.border } : undefined}
                          >
                            {item.planLabel}
                          </span>
                        ) : null}
                        {item.locked ? (
                          <Lock
                            className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground", collapsed && "lg:absolute lg:top-1 lg:right-1 lg:h-2.5 lg:w-2.5")}
                            style={item.planColor ? { color: item.planColor.fg } : undefined}
                            aria-label={item.planLabel ? t("channels.planLocked", "متاح في خطة {plan}").replace("{plan}", item.planLabel) : t("website.locked")}
                          />
                        ) : null}
                        {item.badge ? (
                          <>
                            <span className={cn("shrink-0 whitespace-nowrap text-[11px] font-semibold px-1.5 py-0.5 rounded-md bg-pill text-pill-foreground tabular-nums", collapsed && "lg:hidden")}>
                              {item.badge}
                            </span>
                            {collapsed ? <span aria-hidden="true" className="absolute right-0.5 top-0.5 hidden min-w-4 h-4 px-0.5 place-items-center rounded-full bg-primary text-[9px] font-bold leading-4 text-primary-foreground tabular-nums lg:grid">{item.badge > 99 ? "99+" : item.badge}</span> : null}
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
                                <span title={child.label} className="flex-1 min-w-0 truncate text-start">{child.label}</span>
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
        {/* Edge fades: more nav hidden past an edge fades into the
            sidebar surface instead of ending in a hard half-cut item
            (the clipped look, live review 2026-12-15). Pointer-events
            none, so they never block a link under them. */}
        {navFade.up ? (
          <div aria-hidden="true" data-testid="sidebar-nav-fade-up" className="pointer-events-none absolute inset-x-0 top-0 z-10 h-7 bg-gradient-to-b from-sidebar to-transparent" />
        ) : null}
        {navFade.down ? (
          <div aria-hidden="true" data-testid="sidebar-nav-fade-down" className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-7 bg-gradient-to-t from-sidebar to-transparent" />
        ) : null}
        </div>

        {/* Voice orb dock: reserved slot inside the sidebar bottom so
            the circle never floats over page content (HAMED
            2026-12-24). Inbox/channels are excepted from every
            general rule — their shell stays exactly as it was. */}
        {pathname !== "/cashier/products" && !["/inbox", "/instagram", "/facebook"].some(
          (base) => pathname === base || pathname.startsWith(`${base}/`),
        ) && <VoiceOrbDock collapsed={collapsed} />}

        {/* Account menu — the profile card (prototype fidelity,
            no-scroll): identity, app switching, daily shortcuts,
            theme/language, sign out. See ProfileCard.jsx. */}
        <div className="shrink-0 border-t border-sidebar-border p-2.5">
          <ProfileCard collapsed={collapsed} onClose={onClose} />
        </div>
      </aside>
    </>
  );
}
