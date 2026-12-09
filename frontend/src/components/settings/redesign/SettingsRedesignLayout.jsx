/**
 * The redesign settings shell: new sidebar (physically LEFT in RTL) + content column
 * with search on top of every screen.
 *
 * This replaces the old SettingsLayout (5-group / 12-link sidebar from PR #169) as the
 * wrapper for /settings/* in App.jsx. The old file stays in the tree, untouched, for
 * the coordinator to delete at integration if unreferenced.
 *
 * What is KEPT from the old layout, unchanged in behaviour:
 * - the access provider + route guard (sectionByPath + canSeeSection): typing a
 *   section's address still denies anyone without the grant, and a failed /roles/me
 *   read still leaves the screens usable with the server's own 403s deciding;
 * - cashiers never see the shop sections (the redesign routes answer as a virtual
 *   { permission: "settings:read" } section — see redesignSectionForPath);
 * - /settings/account stays personal: any signed-in member may change their own
 *   password, as the old layout documented;
 * - the scope badge in the header (null for the new routes, which have no manifest
 *   section — ScopeBadge renders nothing then).
 *
 * What is NOT in the sidebar: /settings/agents (still linked from /sales-assistant)
 * and /settings/all (unlisted, as before). Both render inside this chrome.
 *
 * The voice circle/panel lives at the app root (VoiceProvider) and the
 * PR #168 layering rule is not referenced here — but this layout reserves
 * its safe-area gutter in the content column (`.rs-settings-main` in
 * redesign.css): the idle circle's default corner is the physical right,
 * which in RTL is exactly where titles and labels start, so without a
 * gutter it sat on top of them (settings browse 2026-12-08).
 *
 * One title per page: the PAGE owns the visible h1 (RedesignPage /
 * SettingsShell). The header used to repeat the nav label as a second h1
 * above it. The route title still exists for the transition skeleton, so
 * a loading page is titled correctly and never shows the previous page's
 * title. Transitions suspend HERE (nested Suspense around the Outlet),
 * not at the app root: the old root-only Suspense unmounted this whole
 * shell — sidebar, search, access provider — on every lazy navigation,
 * then re-fetched access before the page could fetch its data (the
 * 3–6s white page). Page chunks preload on sidebar hover/focus and at
 * idle, so most navigations never suspend at all.
 */
import React, { Suspense, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Menu } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { sectionByPath } from "@/components/settings/settingsManifest";
import { ScopeBadge, scopeForPath } from "@/components/settings/ui/ScopeBadge";
import "@/components/settings/ui/tokens.css";
import "./redesign.css";
import { SettingsAccessProvider, useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { SETTINGS_READ } from "@/lib/settingsAccess";
import SettingsRedesignSidebar, {
  REDESIGN_ADVANCED_ITEMS,
  REDESIGN_NAV_ITEMS,
} from "./SettingsRedesignSidebar";
import SettingsSearch, { consumePendingSearchHighlight } from "./SettingsSearch";
import SettingsPageSkeleton from "./SettingsPageSkeleton";
import { SettingsSaveFeedbackProvider } from "./SettingsSaveFeedback";
import { preloadAllRedesignRoutes } from "./settingsRedesignRoutes";

/**
 * The virtual section a redesign route answers as, for the route guard.
 *
 * The new routes are not manifest sections, so sectionByPath answers null for them —
 * and null used to mean "open to anyone", which would let a cashier type
 * /settings/shop and walk in. Every shop route answers as a settings:read section
 * instead; /settings/account is personal (any member, like the old profile page);
 * agents/all/anything else stays null and keeps its old behaviour.
 */
export function redesignSectionForPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  if (path === "/settings/account") return { personal: true };
  // Advanced + كل الإعدادات are owner-only by design — the guard must say
  // so, not just the sidebar hiding them (direct URL walked in before).
  if (path === "/settings/advanced/billing") {
    return { permission: SETTINGS_READ, roles: ["owner", "billing_manager"] };
  }
  if (path.startsWith("/settings/advanced/") || path === "/settings/all" || path === "/settings/einvoice/receipts") {
    return { permission: SETTINGS_READ, roles: ["owner"] };
  }
  if (
    path === "/settings/shop" ||
    path.startsWith("/settings/shop/") ||
    path === "/settings/staff" ||
    path === "/settings/receipt" ||
    path === "/settings/returns" ||
    path === "/settings/channels" ||
    path === "/settings/notifications" ||
    path === "/settings/agents"
  ) {
    return { permission: SETTINGS_READ };
  }
  return null;
}

/** The header title for a redesign path: its nav item's label, longest match first. */
export function redesignTitleForPath(pathname, t) {
  const path = (pathname || "").replace(/\/+$/, "");
  const items = [...REDESIGN_NAV_ITEMS, ...REDESIGN_ADVANCED_ITEMS].sort(
    (a, b) => b.to.length - a.to.length,
  );
  for (const item of items) {
    if (path === item.to || path.startsWith(`${item.to}/`)) return t(item.labelKey);
  }
  if (path === "/settings/account") return t("settings.redesign.nav.account", "حسابي");
  if (path === "/settings/agents") return t("settings.redesign.nav.agent", "الوكيل");
  if (path === "/settings/all") return t("settings.redesign.nav.all", "كل الإعدادات");
  return t("settings.title", "الإعدادات");
}

export default function SettingsRedesignLayout() {
  return (
    <SettingsAccessProvider>
      <SettingsSaveFeedbackProvider>
        <SettingsRedesignLayoutBody />
      </SettingsSaveFeedbackProvider>
    </SettingsAccessProvider>
  );
}

export function SettingsRedesignLayoutBody() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useI18n();
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const { access, canSee, loading: accessLoading } = useSettingsAccess();

  // A search selection queues its control to flash. Consuming starts a
  // waiter: the lazy chunk and the page's data render the control AFTER
  // this effect runs, and the old one-shot consume deleted the queue
  // before the control existed (landing at the page top, no highlight).
  React.useEffect(() => {
    consumePendingSearchHighlight();
  }, [pathname]);

  // Warm every settings page chunk at idle: 2–27K each, and a warmed
  // chunk turns the next navigation into a render, not a waterfall.
  React.useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const warm = () => preloadAllRedesignRoutes();
    if (typeof window.requestIdleCallback === "function") {
      const id = window.requestIdleCallback(warm, { timeout: 3000 });
      return () => window.cancelIdleCallback?.(id);
    }
    const id = window.setTimeout(warm, 1200);
    return () => window.clearTimeout(id);
  }, []);

  const section = sectionByPath(pathname) || redesignSectionForPath(pathname);
  const maySeeSection = section ? canSee(section) : true;

  const [logoutError, setLogoutError] = useState("");
  const hamburgerRef = React.useRef(null);
  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError("");
    try {
      await logout();
      navigate("/login", { replace: true });
    } catch {
      setLogoutError(t("settings.layout.signOutFailed", "تعذّر تسجيل الخروج — جرّب تاني."));
    } finally {
      setLoggingOut(false);
    }
  }

  // Mobile drawer: Esc closes, focus is trapped inside while open and
  // returns to the hamburger on close.
  React.useEffect(() => {
    if (!open) return undefined;
    const aside = document.getElementById("rs-settings-sidebar");
    const focusables = () =>
      aside ? [...aside.querySelectorAll("a[href],button:not([disabled])")] : [];
    focusables()[0]?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") { setOpen(false); hamburgerRef.current?.focus(); }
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
  }, [open ]);

  return (
    <div data-settings-ui className="min-h-screen" style={{ background: "var(--st-bg, #f6f6f7)" }}>
      {open && (
        <div className="fixed inset-0 z-30 bg-foreground/20 backdrop-blur-sm lg:hidden" onClick={() => setOpen(false)} />
      )}

      <SettingsRedesignSidebar
        user={user}
        access={access}
        drawerOpen={open}
        onCloseDrawer={() => setOpen(false)}
        onLogout={() => void handleLogout()}
      />

      <div className="lg:pl-[228px] min-w-0" dir={lang === "ar" ? "rtl" : "ltr"} data-settings-content>
        <header className="rs-settings-header px-4 sm:px-6 pt-3 pb-1">
          <div className="rs-settings-content flex items-center gap-3">
            <button
              ref={hamburgerRef}
              className="lg:hidden h-11 w-11 grid place-items-center rounded-lg border border-border hover:bg-surface text-muted-foreground shrink-0"
              onClick={() => setOpen(true)}
              aria-label={t("nav.openMenu")}
              aria-expanded={open}
              aria-controls="rs-settings-sidebar"
            >
              <Menu className="h-5 w-5" />
            </button>
            {/* No page title here: the page owns the one visible h1. */}
            <div className="rs-search-shell min-w-0">
              <SettingsSearch />
            </div>
            <ScopeBadge scope={scopeForPath(pathname)} />
            {logoutError ? <span role="alert" className="text-[12.5px] text-destructive">{logoutError}</span> : null}
          </div>
        </header>
        <main className="rs-settings-main w-full px-4 pb-24 pt-3 sm:px-6 lg:px-6">
          <div className="rs-settings-content">
            {accessLoading && section ? (
              <SettingsPageSkeleton title={redesignTitleForPath(pathname, t)} />
            ) : maySeeSection === false ? (
              <div className="max-w-lg rounded-[var(--st-radius-card,10px)] border border-[var(--st-border)] bg-[var(--st-surface)] p-6 shadow-[var(--st-shadow-card)]">
                <h1 className="font-display text-[18px] font-semibold">{t("settings.access.denied.title")}</h1>
                <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
                  {t("settings.access.denied.body")}
                </p>
                {/* Back goes to the account page: it is personal, so a denied
                    member can always open it — unlike /settings/shop, which
                    would deny them again. */}
                <Link
                  to="/settings/account"
                  className="mt-4 inline-block rounded-lg bg-primary px-3 py-2 text-[13px] font-medium text-primary-foreground"
                >
                  {t("settings.access.denied.back")}
                </Link>
              </div>
            ) : (
              // Nested Suspense: a lazy page chunk suspends only the
              // content column — sidebar, search and the access answer
              // stay mounted. Keyed by pathname so the previous page's
              // content/title can never linger over the new route.
              <Suspense
                key={pathname}
                fallback={<SettingsPageSkeleton title={redesignTitleForPath(pathname, t)} />}
              >
                <Outlet />
              </Suspense>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
