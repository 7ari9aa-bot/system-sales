import React, { useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, ChevronDown, LogOut, Menu, Settings2, X } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useAuth } from "@/lib/AuthContext";
import { accountPrimaryName } from "@/lib/accountDisplay";
import { SETTINGS_NAV_GROUPS, sectionByPath } from "@/components/settings/settingsManifest";
import { ScopeBadge, scopeForPath } from "@/components/settings/ui/ScopeBadge";
import "@/components/settings/ui/tokens.css";
import { SettingsAccessProvider, useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { visibleNavGroups } from "@/lib/settingsAccess";
import Logo from "@/components/dashboard/Logo";
import AccountAvatar from "@/components/dashboard/AccountAvatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

// Settings is an exceptional full-screen workspace: the dashboard shell is
// replaced by this dedicated sidebar + content area.
//
// Two kinds of settings, kept apart: the PERSON signed in (My account) and the SHOP every member
// works on. A cashier changes their own password; only an owner changes the shop's name, team
// or plan.
//
// The sidebar is GENERATED from the manifest, not written here. This file used to hold its own
// six-group list, which is how sections that existed in the router (team, customers, analytics,
// automation, workspace notifications, data) never appeared in the navigation: adding a route
// did not add an entry. `settingsManifest.js` is the one place that says what the Center holds;
// this component only filters it by role and draws it.
/**
 * The account menu's second line: "role · plan". Pure so the contract is
 * testable without mounting the layout.
 *
 * The plan half is the name the server returned for the subscription's plan
 * — the same string the billing page renders from GET /billing/subscription
 * and the pricing page renders from GET /public/markets/{country}. There is
 * deliberately no code->name map here: a local map is a second catalogue,
 * and the last one named a "Growth" plan the catalogue never sold, so the
 * menu contradicted the billing page on every account. A half that is
 * unknown is left out rather than guessed.
 */
export function formatAccountMenuLine({ roleLabel, planName }) {
  return [roleLabel, planName].filter((part) => part != null && part !== "").join(" · ");
}

export default function SettingsLayout() {
  return (
    <SettingsAccessProvider>
      <SettingsLayoutBody />
    </SettingsAccessProvider>
  );
}

/**
 * The account-menu line under the name: role · live plan name.
 *
 * The plan name is the one `GET /billing/subscription` returns — the same
 * `plans.name` the billing page renders — never a hardcoded string: the old
 * `sidebar.role` ("المالك · النمو" / "Owner · Growth") named a plan that does
 * not exist in the catalogue. The role label comes from the `workspace.role.*`
 * keys, the same set the workspace sections use for the signed-in person.
 * No subscription (or a failed read) means the role alone, never a made-up
 * plan; no role either means the plan alone.
 */
export function accountMenuLabel({ roleCode, planName, t }) {
  const roleLabel = roleCode ? t(`workspace.role.${roleCode}`, roleCode) : "";
  return [roleLabel, planName].filter(Boolean).join(" · ");
}

function SettingsLayoutBody() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const t = useT();
  const { lang } = useI18n();
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  // The pill shows the STORE/brand name, never the email: the same rule as
  // the dashboard sidebar. The email only appears as the secondary line
  // inside the opened menu. Fallback: person's name, then the email local part.
  const displayName = accountPrimaryName(user) || "—";
  // What the person may SEE comes from their grant in the active workspace, read once by
  // `SettingsAccessProvider` from /roles/me. The role code is still what the tenant switcher
  // shows; it no longer decides the navigation.
  const { access, canSee, loading: accessLoading } = useSettingsAccess();
  // The account menu's second line names the member's role AND the plan they are
  // actually on. The role comes from the same /roles/me answer above; the plan
  // name comes from GET /billing/subscription, the Plan row's own name — the
  // billing page and the public pricing page render that same string, so the
  // three places cannot disagree. While either read is still in flight (or
  // fails) the line shows the half that is known, never a guessed plan.
  const [subscription, setSubscription] = React.useState(null);
  React.useEffect(() => {
    let alive = true;
    api("/billing/subscription")
      .then((data) => {
        if (alive) setSubscription(data);
      })
      .catch(() => {
        if (alive) setSubscription(null);
      });
    return () => {
      alive = false;
    };
  }, []);
  const roleLabel = access?.roleCode ? t(`members.role.${access.roleCode}`, access.roleCode) : null;
  const accountLine = formatAccountMenuLine({
    roleLabel,
    planName: subscription?.plan?.name ?? null,
  });
  const visibleGroups = visibleNavGroups(SETTINGS_NAV_GROUPS, canSee);
  const section = sectionByPath(pathname);
  const maySeeSection = section ? canSee(section) : true;
  const logoutLabel = t("settings.layout.signOut");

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

      <aside
        dir="ltr"
        className={cn(
          "fixed z-40 inset-y-0 left-0 w-[264px] bg-sidebar border-r border-sidebar-border flex flex-col transition-transform duration-300",
          open ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
        )}
      >
        <div className="h-16 flex items-center gap-2.5 px-5 border-b border-sidebar-border">
          <Logo size={32} />
          <div className="leading-tight min-w-0">
            <div className="font-display font-bold text-[15px] tracking-wide text-foreground whitespace-nowrap truncate">{t("app.name")}</div>
            <div className="text-[11px] text-muted-foreground tracking-wide uppercase whitespace-nowrap truncate">{t("settings.title")}</div>
          </div>
          <button
            className="ml-auto lg:hidden h-8 w-8 grid place-items-center rounded-lg hover:bg-sidebar-accent text-muted-foreground"
            onClick={() => setOpen(false)}
            aria-label={t("nav.closeMenu")}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto scrollbar-thin px-3 py-4 space-y-3">
          {accessLoading && (
            <p className="px-3 text-[12px] text-muted-foreground" aria-busy="true">
              {t("settings.access.checking")}
            </p>
          )}
          {!accessLoading && visibleGroups.map((group) => (
            <div key={group.key}>
              <div className="px-3 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                {t(group.key)}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const active = item.end ? pathname === item.to : pathname.startsWith(item.to);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.to}
                      to={item.to}
                      onClick={() => setOpen(false)}
                      className={cn(
                        "group flex items-center gap-3 px-3 py-2.5 rounded-lg text-[13.5px] font-medium transition-colors",
                        active
                          ? "bg-primary/10 text-primary"
                          : "text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
                      )}
                    >
                      <Icon className={cn("h-[17px] w-[17px] shrink-0", active ? "text-primary" : "text-muted-foreground group-hover:text-foreground")} />
                      <span className="flex-1 min-w-0 truncate">{t(item.labelKey)}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-sidebar-border p-3">
          <Link
            to="/dashboard"
            onClick={() => setOpen(false)}
            className="flex items-center gap-3 px-3 py-2 rounded-lg text-[13.5px] font-medium text-sidebar-foreground hover:bg-sidebar-accent transition-colors"
          >
            <ArrowLeft className="h-[17px] w-[17px] shrink-0 text-muted-foreground" />
            <span className="flex-1 min-w-0 truncate">{t("settings.backToApp")}</span>
          </Link>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button type="button" aria-label={t("settings.layout.accountMenu")} className="mt-2 flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-left transition-colors hover:bg-sidebar-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <AccountAvatar user={user} />
                <div className="leading-tight flex-1 min-w-0">
                  <div className="text-[12.5px] font-medium text-foreground whitespace-nowrap truncate" dir="auto">{displayName}</div>
                  <div className="text-[11px] text-muted-foreground whitespace-nowrap truncate">{accountLine}</div>
                </div>
                <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="right" align="end" sideOffset={8} className="w-64 rounded-xl border border-border bg-popover p-1.5 shadow-lg">
              <DropdownMenuLabel className="px-2 py-2 font-normal">
                <div className="text-[13px] font-medium text-foreground truncate" dir="auto">{displayName}</div>
                {user?.email && <div className="mt-0.5 text-[11px] text-muted-foreground truncate" dir="ltr">{user.email}</div>}
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => { setOpen(false); navigate("/settings"); }} className="h-9 cursor-pointer text-[13px]">
                <Settings2 className="h-4 w-4" />
                <span>{t("nav.settings")}</span>
              </DropdownMenuItem>
              <DropdownMenuItem disabled={loggingOut} onSelect={() => { setOpen(false); void handleLogout(); }} className="h-9 cursor-pointer text-[13px] text-destructive focus:text-destructive">
                <LogOut className="h-4 w-4" />
                <span>{loggingOut ? t("settings.layout.signingOut") : logoutLabel}</span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      <div className="lg:pl-[264px] min-w-0" dir={lang === "ar" ? "rtl" : "ltr"} data-settings-content>
        <header className="sticky top-0 z-20 h-16 bg-background/80 backdrop-blur-md border-b border-border flex items-center gap-3 px-4 sm:px-6">
          <button
            className="lg:hidden h-9 w-9 grid place-items-center rounded-lg border border-border hover:bg-surface text-muted-foreground"
            onClick={() => setOpen(true)}
            aria-label={t("nav.openMenu")}
          >
            <Menu className="h-5 w-5" />
          </button>
          <h1 className={cn("font-display text-[16px] font-semibold whitespace-nowrap truncate", "min-w-0")}>{t("settings.title")}</h1>
          {/* Map §4.0 principle 1: every section shows its scope badge. The header
              is the one place every settings page passes through — including the
              hand-built wrappers (workspace, team) that never render SettingsShell —
              so the badge lives here, derived from the route, and it follows the
              person as they move between Personal / Workspace / Store. */}
          <ScopeBadge scope={scopeForPath(pathname)} />
        </header>
        <main className="w-full px-4 sm:px-6 lg:px-8 py-4">
          {/* The ROUTE guard, in the one place every settings page passes through. Typing a
              section's address used to open it for anyone signed in; the server refused the
              reads, so the page rendered its shell over empty data. */}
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
              {/* Was /settings/profile — a route that never existed (map D8): a
                  denied user clicking "back" landed on the 404 page. */}
              <Link
                to="/settings"
                className="mt-4 inline-block rounded-lg bg-primary px-3 py-2 text-[13px] font-medium text-primary-foreground"
              >
                {t("settings.access.denied.back")}
              </Link>
            </div>
          ) : (
            <Outlet />
          )}
        </main>
      </div>
    </div>
  );
}
