/**
 * Redesign sidebar — the prototype's sidebar exactly (fidelity round 4):
 * 248px, white, physically LEFT; search inside it at the top; 9 nav
 * items; «متقدمة» collapsed group (sub-items indented, no icons);
 * quiet back row and the profile chip pinned at the BOTTOM.
 * Sign-out is NOT on the sidebar face (B2B, HAMED 2026-12-10): it
 * lives in the account page the profile chip opens, like the
 * dashboard profile menu.
 * Approvals/history/registry editor are their own shop function pages
 * (/settings/shop/approvals|history|advanced, 2026-12-16), reached from
 * the shop page's function nav — the sidebar stays one item per area.
 *
 * Advanced is OWNER-ONLY: hidden entirely for non-owners. Plan is
 * top-level for owner + billing_manager, mirroring the route guard.
 */
import React from "react";
import { Link, useLocation } from "react-router-dom";
import {
  ArrowLeft,
  Bell,
  Bot,
  ChevronDown,
  MessageSquare,
  Receipt,
  Settings,
  ShieldCheck,
  Store,
  Undo2,
  Users,
  Wallet,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { accountPrimaryName } from "@/lib/accountDisplay";
import { preloadRedesignRoute } from "./settingsRedesignRoutes";

export const REDESIGN_NAV_ITEMS = [
  { id: "shop", to: "/settings/shop", labelKey: "settings.redesign.nav.shop", icon: Store },
  { id: "staff", to: "/settings/staff", labelKey: "settings.redesign.nav.staff", icon: Users },
  { id: "receipt", to: "/settings/receipt", labelKey: "settings.redesign.nav.receipt", icon: Receipt },
  { id: "returns", to: "/settings/returns", labelKey: "settings.redesign.nav.returns", icon: Undo2 },
  { id: "channels", to: "/settings/channels", labelKey: "settings.redesign.nav.channels", icon: MessageSquare },
  { id: "agent", to: "/settings/agents", labelKey: "settings.redesign.nav.agent", icon: Bot },
  { id: "notifications", to: "/settings/notifications", labelKey: "settings.redesign.nav.notifications", icon: Bell },
  { id: "security", to: "/settings/security", labelKey: "settings.redesign.nav.security", icon: ShieldCheck },
  { id: "plan", to: "/settings/advanced/billing", labelKey: "settings.redesign.nav.plan", icon: Wallet },
];

/** Advanced (collapsed, owner-only), no icons per the prototype. */
export const REDESIGN_ADVANCED_ITEMS = [
  { id: "einvoice", to: "/settings/advanced/einvoice", labelKey: "settings.redesign.nav.advancedEinvoice" },
  { id: "barcode", to: "/settings/advanced/barcode", labelKey: "settings.redesign.nav.advancedBarcode" },
];

/** Only the owner sees Advanced. Anything else hides it. */
export function isRedesignOwner(access) {
  return access?.roleCode === "owner";
}

/** The profile chip's second line: the owner's role, never a hardcoded name. */
export function redesignProfileRoleLine({ roleCode, t }) {
  if (roleCode === "owner") return t("settings.redesign.nav.accountRole", "مالك المحل — حسابي");
  const roleLabel = roleCode ? t(`members.role.${roleCode}`, roleCode) : "";
  return [roleLabel, t("settings.redesign.nav.account", "حسابي")].filter(Boolean).join(" — ");
}

export default function SettingsRedesignSidebar({
  user,
  access,
  onNavigate,
  initialAdvancedOpen = false,
  search = null,
  footerExtra = null,
}) {
  const { t, lang } = useI18n();
  const { pathname } = useLocation();
  const [advancedOpen, setAdvancedOpen] = React.useState(initialAdvancedOpen);
  // Landing directly on an advanced page opens the group so the active
  // item is visible. Billing is the top-level Plan item, not Advanced.
  React.useEffect(() => {
    if (
      pathname === "/settings/advanced/einvoice" ||
      pathname.startsWith("/settings/advanced/einvoice/") ||
      pathname === "/settings/advanced/barcode" ||
      pathname.startsWith("/settings/advanced/barcode/")
    ) setAdvancedOpen(true);
  }, [pathname]);
  const displayName = accountPrimaryName(user) || "—";
  const initial = (displayName || "؟").trim().charAt(0) || "؟";
  const showAdvanced = isRedesignOwner(access);
  const navItems = REDESIGN_NAV_ITEMS.filter((item) => {
    if (!access) return true;
    if (item.id === "plan") return isRedesignOwner(access) || access.roleCode === "billing_manager";
    // Security and notifications are personal areas (own password/
    // devices, own delivery/sounds/quiet hours), like the account page.
    // Their shop/owner function pages are guarded on their own routes.
    if (item.id === "security" || item.id === "notifications") return true;
    return access.permissions?.has("settings:read");
  });
  const isActive = (to) =>
    pathname === to ||
    pathname.startsWith(`${to}/`) ||
    (to === "/settings/advanced/billing" &&
      (pathname === "/settings/plans" || pathname.startsWith("/settings/plans/")));
  const preloadProps = (to) => ({
    onMouseEnter: () => preloadRedesignRoute(to),
    onFocus: () => preloadRedesignRoute(to),
  });

  return (
    <aside
      id="rs-settings-sidebar"
      dir="ltr"
      aria-label={t("settings.redesign.nav.label", "أقسام الإعدادات")}
      className="rs-settings-sidebar"
    >
      <div dir={lang === "ar" ? "rtl" : "ltr"} className="rs-sidebar-inner">
        {search}
        <nav className="rs-sidebar-nav">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = isActive(item.to);
            return (
              <Link
                key={item.to}
                to={item.to}
                {...preloadProps(item.to)}
                aria-current={active ? "page" : undefined}
                onClick={() => onNavigate?.()}
                className={cn("rs-nav-item", active && "on")}
              >
                <Icon aria-hidden="true" />
                <span className="flex-1 min-w-0 truncate">{t(item.labelKey)}</span>
              </Link>
            );
          })}
          {showAdvanced && (
            <>
              <button
                type="button"
                className="rs-adv-toggle"
                aria-expanded={advancedOpen}
                onClick={() => setAdvancedOpen((open) => !open)}
              >
                <Settings aria-hidden="true" />
                <span className="flex-1 min-w-0 truncate text-start">
                  {t("settings.redesign.nav.advanced", "متقدمة")}
                </span>
                <ChevronDown className="rs-nav-chevron" aria-hidden="true" />
              </button>
              {advancedOpen && (
                <div className="rs-adv-items">
                  {REDESIGN_ADVANCED_ITEMS.map((item) => {
                    const active = isActive(item.to);
                    return (
                      <Link
                        key={item.to}
                        to={item.to}
                        {...preloadProps(item.to)}
                        aria-current={active ? "page" : undefined}
                        onClick={() => onNavigate?.()}
                        className={cn("rs-adv-item", active && "on")}
                      >
                        <span className="flex-1 min-w-0 truncate">{t(item.labelKey)}</span>
                      </Link>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </nav>

        <div className="rs-side-foot">
          <Link to="/dashboard" onClick={() => onNavigate?.()} className="rs-nav-item">
            <ArrowLeft aria-hidden="true" />
            <span className="flex-1 min-w-0 truncate">{t("settings.backToApp", "العودة للتطبيق")}</span>
          </Link>
          {footerExtra}
          <Link
            to="/settings/account"
            {...preloadProps("/settings/account")}
            onClick={() => onNavigate?.()}
            aria-current={pathname === "/settings/account" || pathname.startsWith("/settings/account/") ? "page" : undefined}
            className={cn("rs-sidebar-profile", (pathname === "/settings/account" || pathname.startsWith("/settings/account/")) && "on")}
          >
            <span className="rs-avatar" aria-hidden="true">{initial}</span>
            <span className="min-w-0 flex-1 text-start">
              <span className="rs-sidebar-profile-name truncate" title={displayName}>{displayName}</span>
              <span className="rs-sidebar-profile-role truncate">
                {redesignProfileRoleLine({ roleCode: access?.roleCode, t })}
              </span>
            </span>
          </Link>
        </div>
      </div>
    </aside>
  );
}
