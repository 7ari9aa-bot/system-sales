/**
 * The redesign settings shell (fidelity round 4, prototype exact):
 * 248px white sidebar physically LEFT with the search inside it and the
 * profile chip at its bottom; content frame padding 20px, content
 * column max-width 1280px, 16px stack gaps (cards with proper spacing);
 * no header, no drawer — at <=920px the sidebar is a top block.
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
 * - /settings/account and /settings/security stay personal: any signed-in
 *   member may change their own password, as the old layout documented —
 *   except the owner-only security policies/privacy pages, and the shop's
 *   owner-only approvals/history/advanced pages, which the guard refuses
 *   by direct address too, not just by hiding their nav links;
 * - the scope badge under the sidebar search (null for the new routes, which have no manifest
 *   section — ScopeBadge renders nothing then).
 *
 * The voice circle lives at the app root (VoiceProvider); at lg the
 * content reserves a 112px bottom gutter for it (redesign.css) so it
 * never covers rail titles on scroll.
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
import React, { Suspense } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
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
 * instead; /settings/account/* and /settings/security/* are personal (any
 * member, like the old profile page) except the owner-only pages;
 * agents/all/anything else stays null and keeps its old behaviour.
 */
export function redesignSectionForPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  // Owner-only function pages (2026-12-16 split): direct address included.
  if (
    path === "/settings/security/policies" ||
    path === "/settings/security/privacy" ||
    path === "/settings/shop/approvals" ||
    path === "/settings/shop/history" ||
    path === "/settings/shop/advanced"
  ) {
    return { permission: SETTINGS_READ, roles: ["owner"] };
  }
  if (
    path === "/settings/account" ||
    path.startsWith("/settings/account/") ||
    path === "/settings/security" ||
    path.startsWith("/settings/security/")
  ) {
    return { personal: true };
  }
  // Advanced + كل الإعدادات are owner-only by design — the guard must say
  // so, not just the sidebar hiding them (direct URL walked in before).
  if (path === "/settings/advanced/billing") {
    return { permission: SETTINGS_READ, roles: ["owner", "billing_manager"] };
  }
  if (path.startsWith("/settings/advanced/") || path === "/settings/einvoice/receipts") {
    return { permission: SETTINGS_READ, roles: ["owner"] };
  }
  if (
    path === "/settings/shop" ||
    path.startsWith("/settings/shop/") ||
    path === "/settings/staff" ||
    path === "/settings/receipt" ||
    path === "/settings/returns" ||
    path === "/settings/channels" ||
    path.startsWith("/settings/channels/") ||
    path === "/settings/notifications" ||
    path.startsWith("/settings/notifications/") ||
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
  if (path === "/settings/account" || path.startsWith("/settings/account/")) {
    return t("settings.redesign.nav.account", "حسابي");
  }
  if (path === "/settings/agents") return t("settings.redesign.nav.agent", "الوكيل");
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
  const t = useT();
  const { lang } = useI18n();
  const { user } = useAuth();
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

  return (
    <div data-settings-ui className="rs-settings-layout" dir="ltr" style={{ background: "var(--st-bg, #f6f6f7)" }}>
      <SettingsRedesignSidebar
        user={user}
        access={access}
        search={
          <>
            <div className="rs-search-shell">
              <SettingsSearch />
            </div>
          </>
        }
        footerExtra={<ScopeBadge scope={scopeForPath(pathname)} />}
      />

      <div className="rs-settings-mainwrap" dir={lang === "ar" ? "rtl" : "ltr"} data-settings-content>
        <main className="rs-settings-main w-full">
          <div className="rs-settings-content">
            {accessLoading && section ? (
              <SettingsPageSkeleton title={redesignTitleForPath(pathname, t)} />
            ) : maySeeSection === false ? (
              <div className="max-w-lg rounded-none border border-[var(--st-border)] bg-[var(--st-surface)] p-3 shadow-none">
                <h1 className="text-[18px] font-semibold">{t("settings.access.denied.title")}</h1>
                <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
                  {t("settings.access.denied.body")}
                </p>
                <Link
                  to="/settings/account"
                  className="rs-btn rs-btn-primary mt-4"
                >
                  {t("settings.access.denied.back")}
                </Link>
              </div>
            ) : (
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
