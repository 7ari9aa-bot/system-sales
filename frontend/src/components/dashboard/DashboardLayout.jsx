import React, { Suspense, useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { Menu } from "lucide-react";
import AnnouncementBanner from "./AnnouncementBanner";
import ActivitySetupGate from "@/cashier/components/setup/ActivitySetupGate";
import Sidebar from "./Sidebar";
import Header from "./Header";
import GlobalSearch from "./GlobalSearch";
// Lazy: cmdk rides in its own chunk, off the dashboard true-load budget;
// mounted immediately so the Ctrl+K listener is live once it lands.
const CommandPalette = React.lazy(() => import("./CommandPalette"));
import { cn } from "@/lib/utils";
import { useI18n, useOptionalT } from "@/lib/i18n";
import { scheduleIdlePrefetch } from "@/lib/routePrefetch";
import { RoutePageSkeleton } from "@/components/PageSkeletons";
import { RouteErrorBoundary } from "@/lib/routeResilience";
import { SalesStatsProvider } from "@/hooks/useSalesStats";
import { mountRealtimeInvalidation } from "@/lib/realtimeInvalidation";

export default function DashboardLayout() {
  const { pathname } = useLocation();
  const { lang } = useI18n();
  const isDashboardHome = pathname === "/dashboard";
  const isInbox = pathname === "/inbox" || pathname.startsWith("/inbox/") || pathname === "/instagram" || pathname.startsWith("/instagram/") || pathname === "/facebook" || pathname.startsWith("/facebook/");
  // The assistant is a full-screen chat workspace (like ChatGPT): the page never scrolls, the thread
  // sidebar and the conversation each scroll on their own, edge to edge.
  const isAssistant = pathname === "/sales-assistant";
  // Brand Marketing is the same full-height workspace shape: internal
  // sidebar + chat/pages scroll on their own, edge to edge.
  const isBrandMarketing = pathname === "/brand-marketing" || pathname.startsWith("/brand-marketing/");
  // The till screen (sell) is a fixed-height work surface: the page itself
  // never scrolls, only the tables inside it do. It gets the same full-viewport shell as the inbox.
  // Returns and exchanges are work surfaces too (HAMED): the two tables sit side by side
  // from 1024px, the page fills the screen with no whole-page scroll, each table scrolls
  // internally, and search/totals/actions stay visible.
  const isCashierWorkSurface = /^\/cashier\/(pos|purchases|returns|exchanges)\/?$/.test(pathname);
  const isReturns = /^\/cashier\/(returns|exchanges)\/?$/.test(pathname);
  const isFullHeight = isInbox || isAssistant || isBrandMarketing || isCashierWorkSurface;
  // HAMED rule (2026-12-24): every dashboard page except the inbox and
  // its channels is white and fills the screen. Applied at the shell
  // so new pages inherit it automatically. Cashier work surfaces
  // (pos/purchases/returns/exchanges) are already full-height; the
  // other cashier pages fill too — excluding them left a beige void
  // under every one (live 2026-12-24, 7 pages).
  const isFillPage = !isFullHeight;
  // Cashier pages distribute inside the viewport too (their tables
  // scroll internally); a scrolling wrapper broke the height chain
  // and left a void under every cashier page (live 2026-12-24).
  const isNoScrollFill = isDashboardHome || pathname === "/customers" || pathname === "/orders" || pathname.startsWith("/cashier");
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
  // Live numbers shell-wide: a committed order/sale/message invalidates
  // the client caches the moment the hub announces it, so open screens
  // re-read instead of painting pre-change figures until navigation.
  useEffect(() => mountRealtimeInvalidation(), []);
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
    {/* Ctrl/Cmd+K: بحث شامل وتنقّل سريع من أي صفحة في لوحة التحكم. */}
    <Suspense fallback={null}>
      <CommandPalette />
    </Suspense>
    <div data-dashboard-theme-scope className={cn("min-h-screen", isFillPage ? "bg-white" : "bg-background")}>
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} collapsed={collapsed} onToggleCollapse={toggleCollapsed} />
      <div className={cn("flex min-h-dvh flex-col transition-[padding] duration-300", isFillPage && "lg:h-dvh lg:overflow-hidden", collapsed ? "lg:pl-[68px]" : "lg:pl-[248px]")}>
        {isDashboardHome && !isFillPage ? (
          <Header onMenu={() => setSidebarOpen(true)} menuOpen={sidebarOpen} />
        ) : (
          <div className="flex h-12 items-center gap-3 px-4 sm:px-6 lg:hidden">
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
          // Voice-circle gutter (live review 2026-12-15): the fixed circle
          // docks in the physical-right SAFE_GUTTER strip (96px, see
          // FloatingVoiceCall) at lg, so every surface reserves that strip
          // — content ends clear of the circle at any scroll position.
          // Bottom padding alone only cleared the end of a page; at every
          // other scroll position the circle sat over cards/tables (and
          // over the assistant/inbox side columns on full-height pages).
          isInbox && "h-[calc(100dvh-48px)] overflow-hidden p-0 lg:h-dvh lg:pr-24",
          (isAssistant || isBrandMarketing) && "h-[calc(100dvh-48px)] overflow-hidden p-0 lg:h-dvh",
          isCashierWorkSurface && "h-[calc(100dvh-48px)] overflow-hidden p-4 lg:h-dvh lg:p-5",
          // Cards with comfortable spacing (HAMED 2026-12-10): normal page
          // padding around separated cards; below lg the circle is a
          // dismissible FAB and the bottom padding clears the page end.
          !isFullHeight && "flex flex-1 flex-col p-4 pb-8 sm:p-6 sm:pb-8 lg:py-8 lg:pl-8 lg:pr-8 lg:pb-8",
          // Homepage fills the viewport: the voice circle already has
          // its right gutter, so the 112px bottom reserve would only
          // leave a dead band under the command centre.
          // Fill pages own exactly the viewport height on desktop:
          // content distributes inside, nothing clips below the fold
          // and no grey band survives under it (white canvas).
          isFillPage && "min-h-0 bg-white lg:overflow-hidden lg:pb-7 lg:pl-7 lg:pr-7 lg:pt-7"
        )}>
          {/* The shell (sidebar/header) never unmounts for a route chunk:
              only the content area shows a skeleton while the page code
              downloads, instead of the root full-screen fallback. */}
          {/* A page crash stays inside the content area: the shell
              (sidebar/header/session) survives, retry is in place, and
              navigating away clears it via resetKey, without remounting the page.
              Before, one page throw replaced the whole app. */}
          <RouteErrorBoundary resetKey={pathname}>
          <Suspense fallback={isFullHeight ? <RouteSkeleton pathname={pathname} /> : (
            <div className="w-full">
              <RouteSkeleton pathname={pathname} />
            </div>
          )}>
            {/* Content fills the full column width (no cap/centring);
                the skeleton sits in the same full-width column so
                chunk-wait geometry equals final geometry. */}
            {isFullHeight ? <Outlet /> : (
              <div className={cn(
                // min-h-0 on the wrapper itself: without it the flex
                // item's automatic minimum size lets a fill page grow
                // past main's content box, and main's overflow-hidden
                // clips the page bottom (customers work cards, live).
                "flex min-h-0 w-full min-w-0 flex-1 flex-col [&>*]:min-h-0 [&>*]:w-full [&>*]:min-w-0 [&>*]:flex-1",
                // Long pages scroll inside the filled white screen
                // instead of stretching the shell past the viewport;
                // the three command pages distribute without scroll.
                isFillPage && !isNoScrollFill && "scrollbar-thin min-h-0 overflow-y-auto [&>*]:min-h-full",
              )}>
                <Outlet />
              </div>
            )}
          </Suspense>
          </RouteErrorBoundary>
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
