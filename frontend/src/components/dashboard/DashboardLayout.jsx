import React, { Suspense, useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { Menu } from "lucide-react";
import AnnouncementBanner from "./AnnouncementBanner";
import ActivitySetupGate from "@/cashier/components/setup/ActivitySetupGate";
import Sidebar from "./Sidebar";
import Header from "./Header";
import GlobalSearch from "./GlobalSearch";
import { cn } from "@/lib/utils";
import { useI18n, useOptionalT } from "@/lib/i18n";
import { scheduleIdlePrefetch } from "@/lib/routePrefetch";
import { RoutePageSkeleton } from "@/components/PageSkeletons";
import { SalesStatsProvider } from "@/hooks/useSalesStats";

export default function DashboardLayout() {
  const { pathname } = useLocation();
  const { lang } = useI18n();
  const isDashboardHome = pathname === "/dashboard";
  const isInbox = pathname === "/inbox" || pathname === "/instagram" || pathname.startsWith("/instagram/") || pathname === "/facebook" || pathname.startsWith("/facebook/");
  // The assistant is a full-screen chat workspace (like ChatGPT): the page never scrolls, the thread
  // sidebar and the conversation each scroll on their own, edge to edge.
  const isAssistant = pathname === "/sales-assistant";
  // The till screens (sell / exchange) are fixed-height work surfaces: the page itself
  // never scrolls, only the tables inside it do. They get the same full-viewport shell as the inbox.
  // Returns is deliberately NOT one: its two tables are one fixed size with all 10 rows
  // visible, and the totals below them flow below in normal page flow (HAMED) — the page
  // scrolls rather than a table shrinking and hiding rows in its own scroll.
  const isCashierWorkSurface = /^\/cashier\/(pos|exchanges)\/?$/.test(pathname);
  const isReturns = /^\/cashier\/returns\/?$/.test(pathname);
  const isFullHeight = isInbox || isAssistant || isCashierWorkSurface;
  const [sidebarOpen, setSidebarOpen] = useState(false);
  // Mobile drawer: Esc closes + focus trap, like the settings drawer.
  useEffect(() => {
    if (!sidebarOpen) return undefined;
    const aside = document.getElementById("main-sidebar");
    const focusables = () => (aside ? [...aside.querySelectorAll("a[href],button:not([disabled])")] : []);
    focusables()[0]?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") setSidebarOpen(false);
      if (e.key === "Tab") {
        const items = focusables();
        if (!items.length) return;
        const first = items[0], last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sidebarOpen]);
  // Warm the heaviest next routes once the shell has settled (idle only,
  // never on save-data/slow connections — see routePrefetch).
  useEffect(() => { scheduleIdlePrefetch(); }, []);
  const [collapsed, setCollapsed] = useState(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("fihrist:collapsed") === "1";
  });

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try { localStorage.setItem("fihrist:collapsed", next ? "1" : "0"); } catch {}
      return next;
    });
  };

  // Shared stats only where a consumer exists (dashboard home, setup):
  // mounted shell-wide it fired dashboard+overview+previous-window on
  // every page for the sidebar badges alone (loading-root).
  return (
    <SalesStatsProvider enabled={isDashboardHome || pathname === "/setup"}>
    <div data-dashboard-theme-scope className="min-h-screen bg-background">
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} collapsed={collapsed} onToggleCollapse={toggleCollapsed} />
      <div className={cn("flex min-h-dvh flex-col transition-[padding] duration-300", collapsed ? "lg:pl-[68px]" : "lg:pl-[248px]")}>
        {isDashboardHome ? (
          <Header onMenu={() => setSidebarOpen(true)} menuOpen={sidebarOpen} />
        ) : (
          <div className="flex h-12 items-center gap-[3px] px-4 sm:px-6 lg:hidden">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label={lang === "ar" ? "فتح القائمة" : "Open navigation menu"}
              aria-expanded={sidebarOpen}
              aria-controls="main-sidebar"
              className="grid h-11 w-11 shrink-0 place-items-center rounded-lg border border-border text-muted-foreground hover:bg-surface"
            >
              <Menu className="h-5 w-5" />
            </button>
            <GlobalSearch className="min-w-0 flex-1" />
          </div>
        )}
        {/* The platform's live announcement — never on the full-height work
            surfaces, where a shifting banner moves a fixed-height table. */}
        {!isFullHeight && !isReturns && <AnnouncementBanner />}
        {/* First-run "what kind of shop is this?". Renders nothing unless the server says this owner is due. */}
        <ActivitySetupGate />
        <main className={cn(
          "w-full min-w-0",
          (isInbox || isAssistant) && "h-[calc(100dvh-48px)] overflow-hidden p-0 lg:h-dvh",
          isCashierWorkSurface && "h-[calc(100dvh-48px)] overflow-hidden p-[3px] lg:h-dvh",
          // No-gaps density shell (HAMED): content fills the column
          // edge to edge with a 3px separator frame only, no bottom
          // void, no centred max-width column. The one reservation is
          // the physical-right voice gutter at lg (SAFE_GUTTER, 96px):
          // without it the idle voice circle (bottom-24 right-6) sat
          // permanently over the dashboard's bottom-right card — the
          // dashboard grid is full-height and does not scroll the card
          // clear. Content ends where the circle's gutter begins.
          !isFullHeight && "flex flex-1 flex-col p-[3px] lg:pr-[99px]"
        )}>
          {/* The shell (sidebar/header) never unmounts for a route chunk:
              only the content area shows a skeleton while the page code
              downloads, instead of the root full-screen fallback. */}
          <Suspense fallback={isFullHeight ? <RouteSkeleton pathname={pathname} /> : (
            <div className="w-full">
              <RouteSkeleton pathname={pathname} />
            </div>
          )}>
            {/* Content fills the full column width (no cap/centring);
                the skeleton sits in the same full-width column so
                chunk-wait geometry equals final geometry. */}
            {isFullHeight ? <Outlet /> : (
              <div className="flex w-full min-w-0 flex-1 flex-col [&>*]:min-h-0 [&>*]:flex-1">
                <Outlet />
              </div>
            )}
          </Suspense>
        </main>
      </div>
    </div>
    </SalesStatsProvider>
  );
}

/**
 * Content-area skeleton shown while a lazy route chunk downloads.
 * Page-matched (PageSkeletons): the same geometry the page's own
 * data-loading state renders, so chunk-wait and data-wait are one
 * stage with no layout jump between them.
 */
function RouteSkeleton({ pathname }) {
  const t = useOptionalT();
  return (
    <div role="status" aria-label={t("common.loading", "جارٍ التحميل…")}>
      <RoutePageSkeleton pathname={pathname} />
    </div>
  );
}
