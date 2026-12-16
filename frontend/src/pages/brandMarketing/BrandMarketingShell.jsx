import React from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import {
  BarChart3, Brain, CalendarClock, ChevronDown, ClipboardCheck, Image,
  LayoutDashboard, Library, Lock, Megaphone, Menu, MessageSquarePlus,
  Search, Settings, Users, Wrench, X,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import useApplicationPlanGate from "@/hooks/useApplicationPlanGate";
import { BRAND_MARKETING_APPLICATION } from "@/lib/planGate";
import BrandMarketingChat from "./chat/BrandMarketingChat";
import RecentsList from "./chat/RecentsList";
import chatApi from "./chat/chatApi";
import { errorAr } from "./chat/chatModel";
import { bmPath, resolveBrandMarketingRoute } from "./routes";
import { btnGhost, btnPrimary } from "./shared";
import ReviewPage from "./pages/ReviewPage";
import SchedulingPage from "./pages/SchedulingPage";
import StudioPage from "./pages/StudioPage";
import LibraryPage from "./pages/LibraryPage";
import BrandPage from "./pages/BrandPage";
import InsightsPage from "./pages/InsightsPage";
import AccountsPage from "./pages/AccountsPage";
import SettingsPage from "./pages/SettingsPage";
import CampaignsPage from "./pages/CampaignsPage";
import ChannelsPage from "./pages/ChannelsPage";
import OverviewPage from "./pages/OverviewPage";

/**
 * Brand Marketing workspace shell (approved prototype 2026-12-14):
 * chat is home, full-height; an internal sidebar (Codex-adapted) owns
 * new chat / search / review count / library / campaigns / scheduling /
 * channels-tools / more / recents; every other surface is an
 * independent page. Gates are unchanged: apparel-only, plan lock, and
 * NO marketing API call until both are proven. Flag off (API 404) is
 * one honest screen on every subpath.
 */

const NAV_MAIN = [
  { page: "review", label: "مراجعة المحتوى", Icon: ClipboardCheck },
  { page: "library", label: "المكتبة", Icon: Library },
  { page: "campaigns", label: "الحملات", Icon: Megaphone },
  { page: "scheduling", label: "الجدولة", Icon: CalendarClock },
  { page: "channels", label: "القنوات والأدوات", Icon: Wrench },
];
const NAV_MORE = [
  { page: "overview", label: "نظرة عامة", Icon: LayoutDashboard },
  { page: "studio", label: "الاستوديو", Icon: Image },
  { page: "brand", label: "هوية البراند", Icon: Brain },
  { page: "insights", label: "الرؤى", Icon: BarChart3 },
  { page: "accounts", label: "الحسابات", Icon: Users },
  { page: "settings", label: "الإعدادات", Icon: Settings },
];
const NAV_CARD_PAGE = { approval: "review", week: "scheduling" };

function GateScreen({ title, children }) {
  return (
    <main dir="rtl" className="h-full min-h-0 overflow-y-auto bg-background text-foreground">
      <div className="mx-auto max-w-3xl space-y-4 p-6">
        <h1 className="text-2xl font-bold">{title}</h1>
        {children}
      </div>
    </main>
  );
}

export default function BrandMarketingShell() {
  const { activeApp, isLoadingAuth } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const route = resolveBrandMarketingRoute(location.pathname, location.search);

  const apparelProven = activeApp?.vertical === "apparel";
  const apparelOnlyBlocked = Boolean(activeApp) && !apparelProven;
  const marketingGate = useApplicationPlanGate({
    enabled: apparelProven,
    cacheKey: activeApp?.workspace_id || activeApp?.tenant_id || activeApp?.id,
    applicationKey: BRAND_MARKETING_APPLICATION,
    locale: "ar",
  });
  const marketingAllowed = apparelProven && marketingGate.known && !marketingGate.locked;

  const [workspace, setWorkspace] = React.useState(null);
  const [loadError, setLoadError] = React.useState("");
  const [loadErrorStatus, setLoadErrorStatus] = React.useState(null);
  const [context, setContext] = React.useState(null);
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [drawerOpen, setDrawerOpen] = React.useState(false);

  // Sidebar recents/search (real server threads only).
  const [threads, setThreads] = React.useState([]);
  const [archivedThreads, setArchivedThreads] = React.useState([]);
  const [showArchived, setShowArchived] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const [searching, setSearching] = React.useState(false);
  const [threadsLoading, setThreadsLoading] = React.useState(true);
  const [sidebarError, setSidebarError] = React.useState("");

  const loadWorkspace = React.useCallback(async () => {
    if (!marketingAllowed) return null;
    try {
      const data = await api("/marketing/workspace");
      setWorkspace(data);
      setLoadError("");
      setLoadErrorStatus(null);
      return data;
    } catch (e) {
      setLoadErrorStatus(e?.status ?? null);
      setLoadError(errorAr(e, "حدثت مشكلة أثناء تحميل مساحة التسويق، حاول مرة أخرى."));
      return null;
    }
  }, [marketingAllowed]);

  const loadThreads = React.useCallback(async (q = "") => {
    if (!marketingAllowed) return;
    try {
      const payload = await chatApi.listThreads({ q });
      setThreads(Array.isArray(payload) ? payload : payload?.threads || []);
      setSidebarError("");
    } catch (e) {
      // Flag-off is the workspace screen's job; sidebar stays quiet then.
      if (e?.status !== 404) setSidebarError(errorAr(e, "تعذّر تحميل محادثاتك."));
    } finally {
      setThreadsLoading(false);
    }
  }, [marketingAllowed]);

  React.useEffect(() => {
    if (marketingAllowed) {
      loadWorkspace();
      loadThreads();
    }
  }, [marketingAllowed, loadWorkspace, loadThreads]);

  // Deep-link context chip (selected_kind/selected_id), human label only.
  const routeContextKey = route.context ? `${route.context.kind}:${route.context.id}` : "";
  const lastRouteContextRef = React.useRef("");
  React.useEffect(() => {
    if (routeContextKey && lastRouteContextRef.current !== routeContextKey) {
      lastRouteContextRef.current = routeContextKey;
      setContext(route.context);
    }
  }, [routeContextKey, route.context]);

  // Debounced server search for the sidebar.
  const firstSearchRef = React.useRef(true);
  React.useEffect(() => {
    if (!marketingAllowed) return;
    if (firstSearchRef.current) {
      firstSearchRef.current = false;
      return;
    }
    setSearching(true);
    const timer = setTimeout(async () => {
      await loadThreads(search);
      setSearching(false);
    }, 300);
    return () => clearTimeout(timer);
  }, [search, marketingAllowed, loadThreads]);

  React.useEffect(() => {
    setDrawerOpen(false);
    if (NAV_MORE.some((item) => item.page === route.page)) setMoreOpen(true);
  }, [location.pathname, route.page]);

  const refreshCounts = React.useCallback(() => {
    loadWorkspace();
    loadThreads(search);
  }, [loadWorkspace, loadThreads, search]);

  const goPage = (page) => navigate(bmPath(page));
  const newChat = () => {
    setContext(null);
    navigate("/brand-marketing/chat");
  };
  const selectThread = (thread) => navigate(`/brand-marketing/chat/${thread.id}`);

  const archiveThread = async (thread) => {
    try {
      await chatApi.archiveThread(thread.id, true);
      setThreads((rows) => rows.filter((t) => t.id !== thread.id));
      setArchivedThreads((rows) => [{ ...thread, status: "archived" }, ...rows]);
      if (route.threadId === thread.id) navigate("/brand-marketing/chat");
    } catch (e) {
      setSidebarError(errorAr(e, "لم تكتمل الأرشفة، حاول مرة أخرى."));
    }
  };
  const restoreThread = async (thread) => {
    try {
      await chatApi.archiveThread(thread.id, false);
      setArchivedThreads((rows) => rows.filter((t) => t.id !== thread.id));
      setThreads((rows) => [{ ...thread, status: "active" }, ...rows]);
    } catch (e) {
      setSidebarError(errorAr(e, "لم يكتمل الاسترجاع، حاول مرة أخرى."));
    }
  };
  const renameThread = async (thread, title) => {
    try {
      const updated = await chatApi.renameThread(thread.id, title);
      const apply = (rows) =>
        rows.map((t) => (t.id === thread.id ? { ...t, title: updated?.title ?? title } : t));
      setThreads(apply);
      setArchivedThreads(apply);
    } catch (e) {
      setSidebarError(errorAr(e, "لم يكتمل تغيير الاسم، حاول مرة أخرى."));
    }
  };
  const toggleArchived = async () => {
    const next = !showArchived;
    setShowArchived(next);
    if (next) {
      try {
        const payload = await chatApi.listThreads({ archived: true });
        setArchivedThreads(Array.isArray(payload) ? payload : payload?.threads || []);
      } catch (e) {
        setSidebarError(errorAr(e, "تعذّر تحميل المحادثات المؤرشفة، حاول مرة أخرى."));
      }
    }
  };

  const onNavigateCard = (card) => {
    if (card?.selected?.kind && card?.selected?.id != null) {
      setContext({
        kind: card.selected.kind,
        id: card.selected.id,
        label: card.selected.headline || card.selected.title || null,
        revision: card.selected.revision ?? null,
        spec_hash: card.selected.spec_hash ?? null,
      });
    }
    const page = NAV_CARD_PAGE[card?.tab] || card?.tab;
    if (page) goPage(page);
  };

  const talkAbout = (selected) => {
    setContext(selected);
    navigate("/brand-marketing/chat");
  };

  // --- Gates (no marketing API above fires before these pass) ---
  if (apparelOnlyBlocked) {
    return (
      <GateScreen title="404 — الصفحة غير موجودة">
        <p className="text-sm opacity-80">هذا الرابط غير متاح لمتجرك.</p>
        <Link className={btnPrimary} to="/dashboard">العودة إلى لوحة التحكم</Link>
      </GateScreen>
    );
  }
  if (!activeApp) {
    if (isLoadingAuth) {
      return (
        <GateScreen title="تسويق البراند">
          <p aria-live="polite">جارٍ تجهيز مساحة التسويق…</p>
        </GateScreen>
      );
    }
    return (
      <GateScreen title="تسويق البراند">
        <p className="text-sm opacity-80">اختر المتجر أولًا لفتح مساحة التسويق.</p>
        <div className="flex flex-wrap gap-2">
          <Link className={btnPrimary}
            to={`/choose-app?returnTo=${encodeURIComponent(location.pathname + location.search)}`}>
            اختر المتجر
          </Link>
          <Link className={btnGhost} to="/dashboard">العودة إلى لوحة التحكم</Link>
        </div>
      </GateScreen>
    );
  }
  if (apparelProven && marketingGate.loading) {
    return (
      <GateScreen title="تسويق البراند">
        <p aria-live="polite">جارٍ تجهيز مساحة التسويق…</p>
      </GateScreen>
    );
  }
  if (apparelProven && marketingGate.locked) {
    return (
      <GateScreen title="تسويق البراند">
        <div className="space-y-3 rounded-2xl border border-border bg-card p-4" role="alert">
          <p className="flex flex-wrap items-center gap-2 font-semibold">
            <Lock className="h-5 w-5 shrink-0" style={{ color: marketingGate.color.fg }} aria-hidden="true" />
            تسويق البراند غير مشمول في خطتك الحالية.
          </p>
          <p className="text-sm opacity-80">
            هذه الميزة متاحة من خطة{" "}
            <span
              data-testid="brand-marketing-required-plan"
              className="inline-block rounded-md border px-1.5 py-0.5 font-semibold"
              style={{
                backgroundColor: marketingGate.color.bg,
                color: marketingGate.color.fg,
                borderColor: marketingGate.color.border,
              }}
            >
              {marketingGate.label}
            </span>{" "}
            فأعلى. رقِّ الخطة من صفحة الخطط وستُفتح مساحة التسويق من
            الرابط نفسه، دون أن تتأثر بيانات متجرك.
          </p>
          <div className="flex flex-wrap gap-2">
            <Link className={btnPrimary} to={marketingGate.billingUrl}>عرض الخطط</Link>
            <Link className={btnGhost} to="/dashboard">العودة إلى لوحة التحكم</Link>
          </div>
        </div>
      </GateScreen>
    );
  }
  if (apparelProven && !marketingGate.known) {
    return (
      <GateScreen title="تسويق البراند">
        <div className="space-y-3 rounded-2xl border border-border bg-card p-4" role="alert">
          <p className="font-semibold">تعذّر التأكد من خطة متجرك الآن.</p>
          <p className="text-sm opacity-80">
            لم نفتح مساحة التسويق ولم نطلب بياناتها حتى نتأكد، حتى
            لا نعرض معلومة خاطئة عن خطتك.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btnPrimary} onClick={marketingGate.retry}>حاول مرة أخرى</button>
            <Link className={btnGhost} to="/dashboard">العودة إلى لوحة التحكم</Link>
          </div>
        </div>
      </GateScreen>
    );
  }
  if (route.redirect) return <Navigate to={route.redirect} replace />;
  if (loadError && !workspace) {
    const flagOff = loadErrorStatus === 404;
    const forbidden = loadErrorStatus === 403;
    return (
      <GateScreen title="تسويق البراند">
        <div className="space-y-3 rounded-2xl border border-border bg-card p-4" role="alert">
          <p className="font-semibold">{loadError}</p>
          {flagOff ? (
            <p className="text-sm opacity-80">
              لم تُفعَّل هذه المساحة هنا بعد، فلا تُجهَّز منشورات أو تُنشر
              الآن، ولم يتأثر شيء من بيانات متجرك. بمجرد تفعيلها ستُفتح
              من الرابط نفسه مباشرة.
            </p>
          ) : null}
          {forbidden ? (
            <p className="text-sm opacity-80">
              إن كانت الخطة هي السبب فستجد التفاصيل في صفحة الخطط، وإن كانت
              الصلاحية هي السبب فاطلب صلاحية التسويق من صاحب المتجر.
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {forbidden ? <Link className={btnPrimary} to="/settings/plan?tab=compare">عرض الخطط</Link> : null}
            <Link className={btnPrimary} to="/dashboard">العودة إلى لوحة التحكم</Link>
            <Link className={btnGhost} to="/settings/channels">إعدادات القنوات</Link>
            <Link className={btnGhost} to="/website">موقعي</Link>
            {!flagOff ? (
              <button type="button" className={btnGhost} onClick={loadWorkspace}>حاول مرة أخرى</button>
            ) : null}
          </div>
        </div>
      </GateScreen>
    );
  }
  if (!workspace) {
    return (
      <GateScreen title="تسويق البراند">
        <p aria-live="polite">جارٍ تجهيز مساحة التسويق…</p>
      </GateScreen>
    );
  }

  const queueCount = workspace.queue_count ?? 0;
  const navButton = ({ page, label, Icon }) => {
    const active = route.page === page;
    return (
      <button
        key={page}
        type="button"
        onClick={() => goPage(page)}
        aria-current={active ? "page" : undefined}
        data-testid={`bm-nav-${page}`}
        className={`flex min-h-11 w-full items-center gap-2.5 rounded-xl px-3 py-2 text-start text-sm transition-colors focus-visible:outline-2 ${
          active
            ? "bg-surface font-semibold text-foreground"
            : "text-foreground/85 hover:bg-surface"
        }`}
      >
        <Icon className="h-4.5 w-4.5 shrink-0" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {page === "review" && queueCount > 0 ? (
          <span
            data-testid="bm-review-count"
            className="shrink-0 rounded-full bg-foreground px-2 py-0.5 text-xs font-semibold text-background"
          >
            <bdi>{queueCount}</bdi>
          </span>
        ) : null}
      </button>
    );
  };

  const sidebar = (
    <div className="flex h-full min-h-0 flex-col" data-testid="bm-sidebar">
      <div className="shrink-0 space-y-2 p-3 pb-2">
        <p className="px-1 text-sm font-bold text-foreground">تسويق البراند</p>
        <button
          type="button"
          onClick={newChat}
          disabled={threadsLoading}
          data-testid="bm-sidebar-new-chat"
          className="flex min-h-11 w-full items-center gap-2.5 rounded-xl border border-border bg-card px-3 py-2.5 text-sm font-semibold text-foreground shadow-sm transition-colors hover:bg-surface focus-visible:outline-2 disabled:opacity-50"
        >
          <MessageSquarePlus className="h-4.5 w-4.5 shrink-0" aria-hidden="true" />
          محادثة جديدة
        </button>
        <div className="relative">
          <Search
            className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            disabled={threadsLoading}
            placeholder="بحث في المحادثات…"
            aria-label="بحث في محادثات التسويق"
            data-testid="bm-sidebar-search"
            dir="auto"
            className="min-h-11 w-full rounded-xl border border-border bg-card py-2 pe-10 ps-9 text-sm text-foreground outline-none placeholder:text-muted-foreground focus:border-foreground/40 disabled:opacity-60"
          />
          {search ? (
            <button
              type="button"
              onClick={() => setSearch("")}
              aria-label="مسح البحث"
              className="absolute end-1.5 top-1/2 grid h-8 w-8 -translate-y-1/2 place-items-center rounded-lg text-muted-foreground hover:bg-surface hover:text-foreground focus-visible:outline-2"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>
        <nav className="space-y-0.5" aria-label="أقسام تسويق البراند">
          {NAV_MAIN.map(navButton)}
          <button
            type="button"
            onClick={() => setMoreOpen((v) => !v)}
            aria-expanded={moreOpen}
            data-testid="bm-nav-more"
            className="flex min-h-11 w-full items-center gap-2.5 rounded-xl px-3 py-2 text-start text-sm text-foreground/85 transition-colors hover:bg-surface focus-visible:outline-2"
          >
            <ChevronDown
              className={`h-4.5 w-4.5 shrink-0 transition-transform ${moreOpen ? "rotate-180" : ""}`}
              aria-hidden="true"
            />
            <span className="min-w-0 flex-1 truncate">المزيد</span>
          </button>
          {moreOpen ? NAV_MORE.map(navButton) : null}
        </nav>
        <h2 className="px-1 pt-2 text-xs font-semibold text-muted-foreground">الأخيرة</h2>
        {sidebarError ? (
          <p className="px-1 text-xs text-destructive" role="alert">{sidebarError}</p>
        ) : null}
      </div>
      <div className="min-h-0 flex-1">
        <RecentsList
          threads={threads}
          archivedThreads={archivedThreads}
          activeId={route.page === "chat" ? route.threadId : null}
          search={search}
          onSearchChange={setSearch}
          searching={searching}
          onNew={newChat}
          onSelect={selectThread}
          onArchive={archiveThread}
          onRestore={restoreThread}
          onRename={renameThread}
          showArchived={showArchived}
          onToggleArchived={toggleArchived}
          loading={threadsLoading}
          showHeaderActions={false}
        />
      </div>
    </div>
  );

  const pageProps = {
    workspace,
    enabled: marketingAllowed,
    onActivity: refreshCounts,
    reloadWorkspace: loadWorkspace,
  };

  let content;
  switch (route.page) {
    case "chat":
      content = (
        <BrandMarketingChat
          mode={workspace.mode}
          enabled={marketingAllowed}
          initialThreadId={route.threadId}
          onThreadChange={(id) =>
            navigate(id ? `/brand-marketing/chat/${id}` : "/brand-marketing/chat", { replace: true })
          }
          context={context}
          onClearContext={() => setContext(null)}
          onContextChange={setContext}
          onNavigate={onNavigateCard}
          onActivity={refreshCounts}
          showRecents={false}
        />
      );
      break;
    case "review":
      content = <ReviewPage {...pageProps} onTalkAbout={talkAbout} />;
      break;
    case "scheduling":
      content = <SchedulingPage {...pageProps} />;
      break;
    case "studio":
      content = <StudioPage {...pageProps} />;
      break;
    case "library":
      content = <LibraryPage enabled={marketingAllowed} />;
      break;
    case "brand":
      content = <BrandPage enabled={marketingAllowed} />;
      break;
    case "insights":
      content = <InsightsPage enabled={marketingAllowed} />;
      break;
    case "accounts":
      content = <AccountsPage enabled={marketingAllowed} />;
      break;
    case "settings":
      content = <SettingsPage {...pageProps} />;
      break;
    case "campaigns":
      content = <CampaignsPage enabled={marketingAllowed} campaignId={route.campaignId} />;
      break;
    case "channels":
      content = <ChannelsPage enabled={marketingAllowed} />;
      break;
    case "overview":
      content = <OverviewPage {...pageProps} />;
      break;
    default:
      content = (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-6 text-center" data-testid="bm-not-found">
          <h1 className="text-lg font-bold text-foreground">هذه الصفحة غير موجودة</h1>
          <p className="max-w-md text-sm text-muted-foreground">
            هذا الرابط ليس من صفحات تسويق البراند. عُد إلى المحادثة أو اختر قسمًا من القائمة.
          </p>
          <Link className={btnPrimary} to="/brand-marketing/chat">العودة إلى المحادثة</Link>
        </div>
      );
  }

  return (
    <div dir="rtl" className="flex h-full min-h-0 w-full bg-background text-foreground" data-testid="bm-shell">
      <aside className="hidden w-72 shrink-0 border-e border-border lg:block">{sidebar}</aside>

      {drawerOpen ? (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-label="قائمة تسويق البراند">
          <button
            type="button"
            aria-label="إغلاق القائمة"
            className="absolute inset-0 bg-black/40"
            onClick={() => setDrawerOpen(false)}
          />
          <aside className="absolute inset-y-0 start-0 flex w-80 max-w-[85vw] flex-col bg-background shadow-xl">
            <div className="flex shrink-0 items-center justify-end px-3 pt-3">
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="إغلاق"
                className="grid h-10 w-10 place-items-center rounded-xl text-muted-foreground hover:bg-surface hover:text-foreground focus-visible:outline-2"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <div className="min-h-0 flex-1">{sidebar}</div>
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex min-h-12 shrink-0 items-center gap-2 border-b border-border px-3 lg:hidden">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            aria-label="قائمة تسويق البراند"
            data-testid="bm-sidebar-open"
            className="grid h-11 w-11 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2"
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </button>
          <span className="text-sm font-semibold">تسويق البراند</span>
          {queueCount > 0 ? (
            <button
              type="button"
              onClick={() => goPage("review")}
              className="ms-auto rounded-full bg-foreground px-2.5 py-1 text-xs font-semibold text-background"
            >
              مراجعة <bdi>{queueCount}</bdi>
            </button>
          ) : null}
        </div>
        <div className="flex min-h-0 flex-1 flex-col">{content}</div>
      </div>
    </div>
  );
}
