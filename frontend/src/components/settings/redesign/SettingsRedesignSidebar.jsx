/**
 * Redesign sidebar — the prototype's sidebar exactly (fidelity round 4):
 * 248px, white, physically LEFT; search inside it at the top; nav
 * items with plan/einvoice/barcode explicit (P3: no «متقدمة» group);
 * quiet back row and the profile chip pinned at the BOTTOM.
 * Sign-out is NOT on the sidebar face (B2B, HAMED 2026-12-10): it
 * lives in the account page the profile chip opens, like the
 * dashboard profile menu.
 * Approvals/history/registry editor are their own shop function pages
 * (/settings/approvals|history|advanced, 2026-12-16), reached from
 * the shop page's function nav — the sidebar stays one item per area.
 *
 * Einvoice/barcode are OWNER-ONLY: hidden entirely for non-owners.
 * Plan is top-level for owner + billing_manager, mirroring the guard.
 */
import React from "react";
import { Link, useLocation } from "react-router-dom";
import {
  ArrowLeft,
  Bell,
  Bot,
  MessageSquare,
  Receipt,
  ShieldCheck,
  Store,
  Undo2,
  Users,
  Wallet,
  Barcode,
  FileCheck2,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import VoiceOrbDock from "@/voice/VoiceOrbDock";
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
  { id: "plan", to: "/settings/plan", labelKey: "settings.redesign.nav.plan", icon: Wallet },
  { id: "einvoice", to: "/settings/einvoice", labelKey: "settings.redesign.nav.einvoice", icon: FileCheck2, ownerOnly: true },
  { id: "barcode", to: "/settings/barcode", labelKey: "settings.redesign.nav.barcode", icon: Barcode, ownerOnly: true },
  { id: "security", to: "/settings/security", labelKey: "settings.redesign.nav.security", icon: ShieldCheck },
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
  search = null,
  footerExtra = null,
}) {
  const { t, lang } = useI18n();
  const { pathname } = useLocation();
  const displayName = accountPrimaryName(user) || "—";
  const initial = (displayName || "؟").trim().charAt(0) || "؟";
  const navItems = REDESIGN_NAV_ITEMS.filter((item) => {
    if (!access) return true;
    if (item.id === "plan") return isRedesignOwner(access) || access.roleCode === "billing_manager";
    if (item.ownerOnly) return isRedesignOwner(access);
    // Security and notifications are personal areas (own password/
    // devices, own delivery/sounds/quiet hours), like the account page.
    // Their shop/owner function pages are guarded on their own routes.
    if (item.id === "security" || item.id === "notifications") return true;
    return access.permissions?.has("settings:read");
  });
  const isActive = (to) =>
    pathname === to ||
    pathname.startsWith(`${to}/`) ||
    (to === "/settings/plan" &&
      (pathname === "/settings/plan" || pathname.startsWith("/settings/plans/")));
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
        </nav>

        <VoiceOrbDock className="-mx-3 border-sidebar-border" />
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
