/**
 * Redesign sidebar — the prototype's sidebar, as a React component.
 *
 * Profile button on top (owner name + "مالك المحل — حسابي"), 6 nav items, one
 * collapsed Advanced group at the bottom. The sidebar sits on the physical LEFT in
 * RTL: the layout wraps the shell in direction:ltr and this aside pins left-0, the
 * same trick as the prototype (.app{direction:ltr}) and the old SettingsLayout.
 *
 * Advanced is OWNER-ONLY: hidden entirely for non-owners — no toggle, no items, no
 * disabled row. (Differs from the old manifest billing section, which also admitted
 * billing_manager; the redesign brief makes the whole Advanced group owner-only.)
 */
import React from "react";
import { Link, useLocation } from "react-router-dom";
import {
  Activity,
  ArrowLeft,
  Bell,
  Bot,
  ListTree,
  ChevronDown,
  ChevronLeft,
  Landmark,
  LogOut,
  MessageSquare,
  Receipt,
  ScanLine,
  Settings2,
  Store,
  Undo2,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { accountPrimaryName } from "@/lib/accountDisplay";
import { preloadRedesignRoute } from "./settingsRedesignRoutes";

/** v2 top-level items (HAMED 2026-12-08): الوكيل and الخطة والفوترة are
 * top-level, not buried. Plan keeps its /settings/advanced/billing route
 * (no route churn); only its nav home moved. */
export const REDESIGN_NAV_ITEMS = [
  { id: "shop", to: "/settings/shop", labelKey: "settings.redesign.nav.shop", icon: Store },
  { id: "staff", to: "/settings/staff", labelKey: "settings.redesign.nav.staff", icon: Users },
  { id: "receipt", to: "/settings/receipt", labelKey: "settings.redesign.nav.receipt", icon: Receipt },
  { id: "returns", to: "/settings/returns", labelKey: "settings.redesign.nav.returns", icon: Undo2 },
  { id: "channels", to: "/settings/channels", labelKey: "settings.redesign.nav.channels", icon: MessageSquare },
  { id: "agent", to: "/settings/agents", labelKey: "settings.redesign.nav.agent", icon: Bot },
  { id: "notifications", to: "/settings/notifications", labelKey: "settings.redesign.nav.notifications", icon: Bell },
  { id: "plan", to: "/settings/advanced/billing", labelKey: "settings.redesign.nav.plan", icon: Wallet },
];

/** Advanced (collapsed, owner-only): einvoice, barcode/devices, activity,
 * and كل الإعدادات — the safety page where every registry key stays
 * reachable with scope overrides + change-request approval. */
export const REDESIGN_ADVANCED_ITEMS = [
  { id: "einvoice", to: "/settings/advanced/einvoice", labelKey: "settings.redesign.nav.advancedEinvoice", icon: Landmark },
  { id: "barcode", to: "/settings/advanced/barcode", labelKey: "settings.redesign.nav.advancedBarcode", icon: ScanLine },
  { id: "activity", to: "/settings/advanced/activity", labelKey: "settings.redesign.nav.advancedActivity", icon: Activity },
  { id: "all", to: "/settings/all", labelKey: "settings.redesign.nav.all", icon: ListTree },
];

/** Only the owner sees Advanced. Anything else — manager, cashier, unknown — hides it. */
export function isRedesignOwner(access) {
  return access?.roleCode === "owner";
}

/**
 * The profile button's second line. The owner reads "مالك المحل — حسابي"; anyone
 * else reads their own role, never "مالك المحل" — the old layout's hardcoded
 * "المالك · النمو" line is the bug this must not repeat.
 */
export function redesignProfileRoleLine({ roleCode, t }) {
  if (roleCode === "owner") return t("settings.redesign.nav.accountRole", "مالك المحل — حسابي");
  const roleLabel = roleCode ? t(`members.role.${roleCode}`, roleCode) : "";
  return [roleLabel, t("settings.redesign.nav.account", "حسابي")].filter(Boolean).join(" — ");
}

export default function SettingsRedesignSidebar({
  user,
  access,
  onNavigate,
  onLogout,
  initialAdvancedOpen = false,
  drawerOpen = true,
  onCloseDrawer,
}) {
  const { t, lang } = useI18n();
  const { pathname } = useLocation();
  const [advancedOpen, setAdvancedOpen] = React.useState(initialAdvancedOpen);
  // Landing directly on an advanced page: the group starts open so the
  // active item is visible.
  React.useEffect(() => {
    if (pathname.startsWith("/settings/advanced/") || pathname === "/settings/all") setAdvancedOpen(true);
  }, [pathname]);
  // Same identity rule as the dashboard sidebar (PR #174): brand first, then
  // the person's name, then the email local part — never a different name
  // here than the owner sees everywhere else.
  const displayName = accountPrimaryName(user) || "—";
  const initial = (displayName || "؟").trim().charAt(0) || "؟";
  const showAdvanced = isRedesignOwner(access);
  // Nav mirrors the route guard: without settings:read (known answer) the
  // shop items are hidden instead of leading to denied pages. Plan is
  // owner-only like the rest of Advanced. Unknown access shows all —
  // the server's 403s decide, as everywhere else.
  const navItems = REDESIGN_NAV_ITEMS.filter((item) => {
    if (!access) return true;
    if (item.id === "plan") return isRedesignOwner(access) || access.roleCode === "billing_manager";
    return access.permissions?.has("settings:read");
  });
  const isActive = (to) => pathname === to || pathname.startsWith(`${to}/`);
  // Warm the page chunk on hover/focus so the click renders instead of
  // waiting on the network (the layout also preloads everything at idle).
  const preloadProps = (to) => ({
    onMouseEnter: () => preloadRedesignRoute(to),
    onFocus: () => preloadRedesignRoute(to),
  });

  return (
    <aside
      id="rs-settings-sidebar"
      dir="ltr"
      aria-label={t("settings.redesign.nav.label", "أقسام الإعدادات")}
      className={cn(
        "fixed z-40 inset-y-0 left-0 w-[228px] bg-sidebar border-r border-sidebar-border flex flex-col transition-transform duration-300",
        drawerOpen ? "translate-x-0" : "-translate-x-full max-lg:invisible lg:translate-x-0",
      )}
    >
      <div dir={lang === "ar" ? "rtl" : "ltr"} className="flex flex-col flex-1 min-h-0 px-3 py-3.5">
        {onCloseDrawer && (
          <div className="flex justify-end lg:hidden">
            <button
              type="button"
              className="h-8 w-8 grid place-items-center rounded-lg hover:bg-sidebar-accent text-muted-foreground"
              onClick={onCloseDrawer}
              aria-label={t("nav.closeMenu", "إغلاق القائمة")}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}
        <Link
          to="/settings/account"
          {...preloadProps("/settings/account")}
          onClick={() => {
            onNavigate?.();
            onCloseDrawer?.();
          }}
          aria-current={pathname === "/settings/account" ? "page" : undefined}
          className={cn("rs-sidebar-profile", pathname === "/settings/account" && "on")}
        >
          <span className="rs-avatar" aria-hidden="true">{initial}</span>
          <span className="min-w-0 flex-1 text-start">
            <span className="rs-sidebar-profile-name truncate" title={displayName}>{displayName}</span>
            <span className="rs-sidebar-profile-role truncate">
              {redesignProfileRoleLine({ roleCode: access?.roleCode, t })}
            </span>
          </span>
          <ChevronLeft className={`rs-nav-chevron h-4 w-4 shrink-0 text-muted-foreground ${lang === "ar" ? "" : "rotate-180"}`} aria-hidden="true" />
        </Link>

        <div className="rs-sidebar-label">{t("settings.redesign.nav.groupLabel", "إعدادات المحل")}</div>
        <nav className="flex flex-col gap-0.5 flex-1 min-h-0 overflow-y-auto">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = isActive(item.to);
            return (
              <Link
                key={item.to}
                to={item.to}
                {...preloadProps(item.to)}
                aria-current={active ? "page" : undefined}
                onClick={() => {
                  onNavigate?.();
                  onCloseDrawer?.();
                }}
                className={cn("rs-nav-item", active && "on")}
              >
                <Icon aria-hidden="true" />
                <span className="flex-1 min-w-0 truncate">{t(item.labelKey)}</span>
                <ChevronLeft className={`rs-nav-chevron ${lang === "ar" ? "" : "rotate-180"}`} aria-hidden="true" />
              </Link>
            );
          })}
        </nav>

        <div className="flex-none pt-2">
          {showAdvanced && (
            <>
              <button
                type="button"
                className="rs-adv-toggle"
                aria-expanded={advancedOpen}
                onClick={() => setAdvancedOpen((open) => !open)}
              >
                <Settings2 aria-hidden="true" />
                {/* One short line: the long sentence wrapped to two lines
                    and clipped. The items it listed are right below it
                    when expanded. */}
                <span className="flex-1 min-w-0 truncate text-start">
                  {t("settings.redesign.nav.advanced", "إعدادات متقدمة")}
                </span>
                <ChevronDown className="rs-nav-chevron" aria-hidden="true" />
              </button>
              {advancedOpen && (
                <div className="rs-adv-items">
                  {REDESIGN_ADVANCED_ITEMS.map((item) => {
                    const Icon = item.icon;
                    const active = isActive(item.to);
                    return (
                      <Link
                        key={item.to}
                        to={item.to}
                        aria-current={active ? "page" : undefined}
                        onClick={() => {
                          onNavigate?.();
                          onCloseDrawer?.();
                        }}
                        className={cn("rs-adv-item", active && "on")}
                      >
                        <Icon aria-hidden="true" />
                        <span className="flex-1 min-w-0 truncate">{t(item.labelKey)}</span>
                      </Link>
                    );
                  })}
                </div>
              )}
            </>
          )}
          <div className="mt-3 border-t border-sidebar-border pt-3">
            <Link
              to="/dashboard"
              onClick={() => {
                onNavigate?.();
                onCloseDrawer?.();
              }}
              className="rs-nav-item"
            >
              <ArrowLeft aria-hidden="true" />
              <span className="flex-1 min-w-0 truncate">{t("settings.backToApp", "العودة للتطبيق")}</span>
            </Link>
            {onLogout && (
              <button type="button" className="rs-nav-item" onClick={onLogout}>
                <LogOut aria-hidden="true" />
                <span className="flex-1 min-w-0 truncate">{t("settings.layout.signOut", "تسجيل الخروج")}</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </aside>
  );
}
