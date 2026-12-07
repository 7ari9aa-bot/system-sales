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
 * The voice circle/panel is untouched: it lives at the app root (VoiceProvider), not
 * in this layout, and the PR #168 layering rule is not referenced here.
 */
import React, { useState } from "react";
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
  if (
    path === "/settings/shop" ||
    path.startsWith("/settings/shop/") ||
    path === "/settings/staff" ||
    path === "/settings/receipt" ||
    path === "/settings/returns" ||
    path === "/settings/channels" ||
    path === "/settings/notifications" ||
    path.startsWith("/settings/advanced/")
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
  if (path === "/settings/agents") return t("settings.nav.aiAgents", "الذكاء الاصطناعي والوكلاء");
  if (path === "/settings/all") return t("settings.nav.all", "كل الإعدادات");
  return t("settings.title", "الإعدادات");
}

export default function SettingsRedesignLayout() {
  return (
    <SettingsAccessProvider>
      <SettingsRedesignLayoutBody />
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

  // A search selection queues its control to flash; consume it once the new page
  // has rendered (the target control belongs to the page, not to this shell).
  React.useEffect(() => {
    consumePendingSearchHighlight();
  }, [pathname]);

  const section = sectionByPath(pathname) || redesignSectionForPath(pathname);
  const maySeeSection = section ? canSee(section) : true;

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
      navigate("/login", { replace: true });
    } finally {
      setLoggingOut(false);
    }
  }

  return (
    <div data-dashboard-theme-scope data-settings-ui className="min-h-screen bg-background">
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

      <div className="lg:pl-[272px] min-w-0" dir={lang === "ar" ? "rtl" : "ltr"} data-settings-content>
        <header className="sticky top-0 z-20 bg-background/80 backdrop-blur-md border-b border-border px-4 sm:px-6 pt-3 pb-2">
          <div className="flex items-center gap-3 max-w-[1060px] mx-auto w-full">
            <button
              className="lg:hidden h-9 w-9 grid place-items-center rounded-lg border border-border hover:bg-surface text-muted-foreground shrink-0"
              onClick={() => setOpen(true)}
              aria-label={t("nav.openMenu")}
            >
              <Menu className="h-5 w-5" />
            </button>
            <h1 className="font-display text-[16px] font-semibold whitespace-nowrap truncate min-w-0">
              {redesignTitleForPath(pathname, t)}
            </h1>
            <ScopeBadge scope={scopeForPath(pathname)} />
          </div>
          <div className="max-w-[1060px] mx-auto w-full">
            <SettingsSearch />
          </div>
        </header>
        <main className="w-full px-4 sm:px-6 lg:px-8 py-4">
          <div className="max-w-[1060px] mx-auto w-full">
            {accessLoading && section ? (
              <p className="px-1 py-8 text-[13px] text-muted-foreground" aria-busy="true">
                {t("settings.access.checking")}
              </p>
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
              <Outlet />
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
