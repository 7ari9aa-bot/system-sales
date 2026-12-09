import React from "react";
import { useNavigate } from "react-router-dom";
import {
  Bell,
  Bot,
  Camera,
  ChevronLeft,
  ChevronUp,
  CircleUserRound,
  Keyboard,
  Languages,
  LifeBuoy,
  Loader2,
  LogOut,
  Moon,
  Settings,
  Sun,
  UserPlus,
  Wallet,
  X,
} from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { useTheme } from "@/lib/themeContext";
import { cn } from "@/lib/utils";
import { useAuth } from "@/lib/AuthContext";
import { accountPrimaryName } from "@/lib/accountDisplay";
import { activeTenant } from "@/lib/activeTenant";
import { activeApp } from "@/lib/apps";
import { api } from "@/lib/api";
import { prefetchHandlers } from "@/lib/routePrefetch";
import { fetchPlanPrices, planPriceLine } from "@/lib/planPrices";
import { planDisplayName, TRIAL_DAYS } from "@/lib/planCatalogue";
import AccountAvatar from "@/components/dashboard/AccountAvatar";
import AppSwitcher, { verticalLabel } from "@/components/dashboard/AppSwitcher";
import useAvatarUpload from "@/hooks/useAvatarUpload";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

/**
 * The profile card — HAMED's approved prototype (artifact
 * krt-lbrwfyl-ljdyd), NO-SCROLL condition: the whole card, logout
 * included, is visible at once. There is deliberately no overflow-y,
 * no max-height and no internal scroll anywhere in this file or in
 * AppSwitcher; density (32px app rows, 29px tiles, capped app list)
 * is what makes it fit, not a scrollbar.
 *
 * Every tile is a real destination that exists in App.jsx:
 * account /settings/account, notifications /notifications (the full
 * page — sounds/delivery switches stay in /settings/notifications),
 * agent /settings/agents, invite /settings/staff, support mailto
 * (the Header's support address), shortcuts dialog (below, also on
 * "?"), billing /settings/advanced/billing, all settings /settings
 * (Ctrl+,). Numbers are real or absent: the unread badge comes from
 * GET /notifications/unread-count, the plan chip/billing line from
 * GET /billing/subscription, the new-app price from the public plan
 * catalogue (fetchPlanPrices) — all read once when the card opens,
 * all silent on failure (honest generic copy, never a fake number).
 */

// Only shortcuts the app really handles: Ctrl+, (Sidebar), ? (here),
// F2 (till confirm), Esc (dialogs), arrows on the voice circle,
// Enter to send. The Header help dialog lists the same set.
export const PROFILE_SHORTCUTS = [
  { keys: "Ctrl + ,", labelKey: "help.shortcuts.settings" },
  { keys: "?", labelKey: "help.shortcuts.list" },
  { keys: "F2", labelKey: "help.shortcuts.confirmSale" },
  { keys: "Enter", labelKey: "help.shortcuts.sendMessage" },
  { keys: "← ↑ ↓ →", labelKey: "help.shortcuts.moveCircle" },
  { keys: "Esc", labelKey: "help.shortcuts.closeDialog" },
];

/** Role gates for tiles, mirroring the settings redesign sidebar:
 * billing is owner/billing_manager, invite + agent need a settings
 * role. An unknown role shows the tiles — the server's 403 decides,
 * as everywhere else; a known staff/cashier role hides them. */
export function profileCardGates(roleCode) {
  if (!roleCode) return { billing: true, invite: true, agent: true };
  return {
    billing: roleCode === "owner" || roleCode === "billing_manager",
    invite: ["owner", "admin", "manager"].includes(roleCode),
    agent: ["owner", "admin", "manager", "billing_manager"].includes(roleCode),
  };
}

const SECTION = "px-[7px] pt-1 pb-px";
const LABEL = "px-1 pb-0.5 text-[10.5px] font-bold leading-4 text-[#71807a] dark:text-[#9aa7a1]";
const HAIRLINE = "border-t border-[#e3dbcd] dark:border-[#343b38]";

function Segmented({ label, value, options, onChange }) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="ms-auto flex shrink-0 items-center gap-0.5 rounded-full bg-[#f6f2ec] p-0.5 dark:bg-[#262b29]"
    >
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(option.value)}
            className={cn(
              "min-h-[23px] rounded-full px-2 text-[11px] font-semibold leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0b7a68]",
              selected
                ? "bg-white font-bold text-[#0b7a68] shadow-[0_1px_4px_rgba(28,35,33,0.18)] dark:bg-[#343b38] dark:text-[#2fbfa3] dark:shadow-[0_1px_4px_rgba(0,0,0,0.45)]"
                : "text-[#71807a] hover:text-[#1c2321] dark:text-[#9aa7a1] dark:hover:text-[#edf2f0]",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export default function ProfileCard({ collapsed = false, onClose }) {
  const navigate = useNavigate();
  const t = useT();
  const { lang, setLang } = useI18n();
  const isAr = lang === "ar";
  const { theme, setTheme } = useTheme();
  const { user, logout } = useAuth();
  const avatar = useAvatarUpload();
  const [open, setOpen] = React.useState(false);
  const [shortcutsOpen, setShortcutsOpen] = React.useState(false);
  const [loggingOut, setLoggingOut] = React.useState(false);
  const [logoutError, setLogoutError] = React.useState("");
  // Real-or-absent card data, read once per open (see header comment).
  const [unreadCount, setUnreadCount] = React.useState(null);
  const [subscription, setSubscription] = React.useState(null);
  const [newAppPrice, setNewAppPrice] = React.useState(null);

  const displayName = accountPrimaryName(user) || "—";
  const personName = String(user?.full_name || "").trim();
  const userEmail = user?.email || "—";
  const tenant = activeTenant(user);
  const roleCode = tenant?.role_code || activeApp(user)?.role_code || null;
  const roleLabel =
    roleCode === "owner"
      ? t("account.card.roleOwner", "مالك المحل")
      : roleCode
        ? t(`members.role.${roleCode}`, roleCode)
        : "";
  const gates = profileCardGates(roleCode);
  const currentApp = activeApp(user);
  const triggerSub = currentApp
    ? ["apparel", "restaurant", "pharmacy", "shoes", "retail"].includes(currentApp.vertical)
      ? `${t("account.card.appWord", "تطبيق")} • ${verticalLabel(currentApp.vertical, isAr ? "ar" : "en", true)}`
      : t("account.card.appWord", "تطبيق")
    : "";

  // "?" opens the shortcuts list — never while typing, never with a
  // modifier (Ctrl+?/Alt+? belong to the browser/OS).
  React.useEffect(() => {
    function handleKeyDown(event) {
      if (event.key !== "?" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
      ) {
        return;
      }
      event.preventDefault();
      setOpen(false);
      setShortcutsOpen(true);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  React.useEffect(() => {
    if (!open) return undefined;
    let alive = true;
    const country = user?.tenants?.some((row) => row.currency === "SAR") ? "SA" : "EG";
    Promise.allSettled([
      api("/notifications/unread-count"),
      api("/billing/subscription"),
      fetchPlanPrices(country),
    ]).then(([unread, sub, prices]) => {
      if (!alive) return;
      if (unread.status === "fulfilled") {
        const count = Number(unread.value?.count);
        setUnreadCount(Number.isFinite(count) ? count : null);
      }
      if (sub.status === "fulfilled") setSubscription(sub.value || null);
      if (prices.status === "fulfilled") {
        setNewAppPrice(planPriceLine(prices.value, "starter", isAr ? "ar" : "en"));
      }
    });
    return () => {
      alive = false;
    };
    // isAr only formats the price line; re-reading on language flip
    // while open is correct and cheap (card-open reads only).
  }, [open, isAr, user]);

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    setLogoutError("");
    try {
      await logout();
      setOpen(false);
      onClose?.();
      navigate("/login", { replace: true });
    } catch {
      setLogoutError(t("settings.layout.signOutFailed", "تعذّر تسجيل الخروج — جرّب تاني."));
    } finally {
      setLoggingOut(false);
    }
  }

  const go = (to) => () => {
    onClose?.();
    navigate(to);
  };

  const planCode = subscription?.plan?.code || null;
  const planName = planCode
    ? planDisplayName(planCode, isAr ? "ar" : "en")
    : subscription?.plan?.name || subscription?.plan_name || null;
  const periodEnd = subscription?.current_period_end
    ? new Date(subscription.current_period_end)
    : null;
  // Bidi-clean billing line: plan/status are isolated with <bdi> and
  // the date is an LTR-isolated run, so an Arabic-Indic date can
  // never be reordered by the surrounding RTL text (it rendered
  // year-first before this).
  const billingStatus = subscription?.status
    ? t(`settings.billing.plan.statuses.${subscription.status}`, subscription.status)
    : null;
  const billingDate =
    periodEnd && !Number.isNaN(periodEnd.getTime())
      ? // ar-EG embeds RLM marks that reorder the segments even
        // inside an LTR isolate; strip bidi controls so the isolated
        // run renders day/month/year in logical order.
        periodEnd
          .toLocaleDateString(isAr ? "ar-EG" : "en-GB")
          .replace(/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "")
      : null;
  const billingDateLabel = t(
    subscription?.status === "trialing" ? "account.card.trialEnds" : "account.card.renews",
    subscription?.status === "trialing" ? "التجربة تنتهي" : "التجديد",
  );
  const billingSub = planName ? (
    <>
      <bdi>{planName}</bdi>
      {billingStatus ? (
        <>
          {" • "}
          <bdi>{billingStatus}</bdi>
        </>
      ) : null}
      {billingDate ? (
        <>
          {" • "}
          {billingDateLabel}{" "}
          <bdi dir="ltr" className="[unicode-bidi:isolate]">
            {billingDate}
          </bdi>
        </>
      ) : null}
    </>
  ) : (
    t("account.card.billingSub", "خطتك وفواتيرك وتجديدك")
  );

  const tiles = [
    { id: "account", icon: CircleUserRound, label: t("settings.redesign.nav.account", "حسابي"), path: "/settings/account", onSelect: go("/settings/account") },
    {
      id: "notifications",
      icon: Bell,
      label: t("settings.redesign.nav.notifications", "التنبيهات"),
      badge: unreadCount > 0 ? (unreadCount > 99 ? "99+" : String(unreadCount)) : null,
      path: "/notifications", onSelect: go("/notifications"),
    },
    gates.agent && {
      id: "agent",
      icon: Bot,
      label: t("settings.redesign.nav.agent", "الوكيل"),
      path: "/settings/agents", onSelect: go("/settings/agents"),
    },
    gates.invite && {
      id: "invite",
      icon: UserPlus,
      label: t("account.card.invite", "دعوة موظف"),
      path: "/settings/staff", onSelect: go("/settings/staff"),
    },
    {
      id: "support",
      icon: LifeBuoy,
      label: t("account.card.support", "المساعدة والدعم"),
      onSelect: () => window.location.assign("mailto:support@fihrist.world"),
    },
    {
      id: "shortcuts",
      icon: Keyboard,
      label: t("account.card.shortcuts", "اختصارات المفاتيح"),
      kbd: "?",
      onSelect: (event) => {
        event.preventDefault();
        setOpen(false);
        setShortcutsOpen(true);
      },
    },
  ].filter(Boolean);

  return (
    <>
      {logoutError ? (
        <p role="alert" className="px-2 pb-2 text-[12px] text-destructive">
          {logoutError}
        </p>
      ) : null}
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            title={collapsed ? displayName : undefined}
            aria-label={t("account.menu")}
            className={cn(
              "flex w-full items-center rounded-xl transition-all cursor-pointer select-none",
              collapsed
                ? "gap-[3px] px-2.5 py-2 hover:bg-sidebar-accent border border-sidebar-border/60 bg-sidebar/50 lg:justify-center lg:p-1.5 lg:border-0 lg:bg-transparent"
                : "gap-[3px] px-2.5 py-2 hover:bg-sidebar-accent border border-sidebar-border/60 bg-sidebar/50",
            )}
          >
            <AccountAvatar user={user} className="h-[38px] w-[38px] text-[14px]" />
            <div className={cn("flex-1 min-w-0 text-start", collapsed && "lg:hidden")}>
              <div className="truncate text-[14px] font-semibold leading-5 text-foreground" dir="auto">
                {displayName}
              </div>
              {triggerSub ? (
                <div className="truncate text-[11.5px] leading-4 text-muted-foreground" dir="auto">
                  {triggerSub}
                </div>
              ) : null}
            </div>
            <ChevronUp
              className={cn(
                "h-4 w-4 shrink-0 text-muted-foreground transition-transform",
                open && "rotate-180",
                collapsed && "lg:hidden",
              )}
              aria-hidden="true"
            />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          side={collapsed ? "right" : "top"}
          align={isAr ? "end" : "start"}
          collisionPadding={8}
          sideOffset={10}
          dir={isAr ? "rtl" : "ltr"}
          data-testid="profile-card"
          className="w-[336px] max-w-[calc(100vw-24px)] rounded-2xl border border-[#e3dbcd] bg-white p-0 text-[#1c2321] shadow-2xl dark:border-[#343b38] dark:bg-[#222725] dark:text-[#edf2f0] max-[760px]:w-[calc(100vw-16px)] animate-in fade-in-50 zoom-in-95"
        >
          {/* 1) Identity */}
          <div className="relative flex items-center gap-[3px] px-[11px] pt-1.5 pb-1">
            <span className="relative shrink-0">
              <button
                type="button"
                disabled={avatar.busy}
                onClick={() => avatar.pick()}
                aria-label={t(user?.avatar_url ? "account.avatar.change" : "account.avatar.add")}
                className="group relative block rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0b7a68]"
              >
                <AccountAvatar user={user} />
                <span
                  aria-hidden="true"
                  className="absolute inset-0 grid place-items-center rounded-full bg-black/45 text-white opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                >
                  {avatar.busy ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Camera className="h-3.5 w-3.5" />
                  )}
                </span>
              </button>
              {user?.avatar_url ? (
                <button
                  type="button"
                  disabled={avatar.busy}
                  aria-label={t("account.avatar.remove")}
                  onClick={() => {
                    if (window.confirm(t("rd.account.avatar.removeConfirm", "تشيل صورة الحساب؟"))) {
                      void avatar.remove();
                    }
                  }}
                  className="absolute -bottom-0.5 -end-0.5 grid h-3.5 w-3.5 place-items-center rounded-full border border-[#e3dbcd] bg-white text-[#71807a] hover:text-[#cf3f3f] dark:border-[#343b38] dark:bg-[#222725]"
                >
                  <X className="h-2.5 w-2.5" aria-hidden="true" />
                </button>
              ) : null}
            </span>
            <div className="min-w-0 flex-1 pe-8">
              <div className="flex items-center gap-[3px]">
                <span className="truncate text-[14px] font-bold leading-5" dir="auto">
                  {displayName}
                </span>
                {roleLabel ? (
                  <span className="shrink-0 rounded-full bg-[#e4f3ef] px-1.5 py-px text-[10px] font-bold leading-4 text-[#0b7a68] dark:bg-[#123730] dark:text-[#2fbfa3]">
                    {roleLabel}
                  </span>
                ) : null}
              </div>
              <div className="truncate text-[11px] leading-4 text-[#71807a] dark:text-[#9aa7a1]">
                {personName && personName !== displayName ? (
                  <>
                    <span dir="auto">{personName}</span>
                    {" • "}
                  </>
                ) : null}
                <span dir="ltr">{userEmail}</span>
              </div>
            </div>
            <button
              type="button"
              aria-label={t("account.card.close", "إغلاق")}
              onClick={() => setOpen(false)}
              className="absolute end-1.5 top-1.5 grid h-8 w-8 place-items-center rounded-lg text-[#71807a] hover:bg-[#f6f2ec] hover:text-[#1c2321] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0b7a68] dark:text-[#9aa7a1] dark:hover:bg-[#262b29] dark:hover:text-[#edf2f0]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
            <input
              ref={avatar.inputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              aria-label={t("account.avatar.pick")}
              className="sr-only"
              onChange={avatar.upload}
            />
          </div>
          {avatar.error ? (
            <p role="alert" className="px-[11px] pb-1 text-[11.5px] text-[#cf3f3f] dark:text-[#ff7a6e]">
              {avatar.error}
            </p>
          ) : null}
          {avatar.notice ? (
            <p role="status" className="px-[11px] pb-1 text-[11.5px] text-[#71807a] dark:text-[#9aa7a1]">
              {avatar.notice}
            </p>
          ) : null}

          {/* 2) Apps — one click, never a logout */}
          <div className={cn(HAIRLINE, SECTION)}>
            <AppSwitcher
              onNavigate={onClose}
              currentPlan={planName ? { code: planCode, label: planName } : null}
              newAppSub={
                newAppPrice
                  ? t("account.card.newAppPrice", {
                      price: newAppPrice,
                      days: TRIAL_DAYS,
                    })
                  : t("account.card.newAppTrial", { days: TRIAL_DAYS })
              }
            />
          </div>

          {/* 3) Daily shortcuts */}
          <div className={cn(HAIRLINE, SECTION)}>
            <div className={LABEL}>{t("account.card.shortcutsLabel", "اختصارات بتفيدك كل يوم")}</div>
            <div className="grid grid-cols-2 gap-1">
              {tiles.map((tile) => (
                <DropdownMenuItem
                  key={tile.id}
                  {...(tile.path ? prefetchHandlers(tile.path) : {})}
                  onSelect={tile.onSelect}
                  className="w-full flex-nowrap min-h-[29px] gap-[3px] rounded-[9px] border border-[#e3dbcd] px-2 py-0 text-[12px] font-semibold text-[#1c2321] focus:bg-[#f6f2ec] focus:text-[#1c2321] dark:border-[#343b38] dark:text-[#edf2f0] dark:focus:bg-[#262b29] dark:focus:text-[#edf2f0] [&>svg]:h-[18px] [&>svg]:w-[18px]"
                >
                  <tile.icon className="shrink-0 text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate">{tile.label}</span>
                  {tile.badge ? (
                    <span className="shrink-0 rounded-full bg-[#cf3f3f] px-1.5 py-px text-[10px] font-bold leading-4 text-white tabular-nums dark:bg-[#ff7a6e] dark:text-[#2b1210]">
                      {tile.badge}
                    </span>
                  ) : null}
                  {tile.kbd ? (
                    <kbd className="shrink-0 rounded border border-[#e3dbcd] bg-[#efe9dd] px-1 font-mono text-[10px] leading-4 text-[#71807a] dark:border-[#343b38] dark:bg-[#2b302d] dark:text-[#9aa7a1]">
                      {tile.kbd}
                    </kbd>
                  ) : null}
                </DropdownMenuItem>
              ))}
            </div>
            {gates.billing ? (
              <DropdownMenuItem
                {...prefetchHandlers("/settings/advanced/billing")}
                onSelect={go("/settings/advanced/billing")}
                className="mt-1 w-full flex-nowrap items-center min-h-[31px] gap-[3px] rounded-[9px] px-2 py-0 text-[#1c2321] focus:bg-[#f6f2ec] focus:text-[#1c2321] dark:text-[#edf2f0] dark:focus:bg-[#262b29] dark:focus:text-[#edf2f0] [&>svg]:h-[18px] [&>svg]:w-[18px]"
              >
                <Wallet className="shrink-0 self-center text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
                <span className="min-w-0 flex-1 self-center">
                  <span className="block truncate text-[12.5px] font-semibold leading-4">
                    {t("settings.redesign.nav.plan", "الخطة والفوترة")}
                  </span>
                  <span className="block truncate text-[10.5px] leading-[14px] text-[#71807a] dark:text-[#9aa7a1]">
                    {billingSub}
                  </span>
                </span>
                <ChevronLeft
                  className={cn("h-4 w-4 shrink-0 self-center text-[#71807a] dark:text-[#9aa7a1]", !isAr && "rotate-180")}
                  aria-hidden="true"
                />
              </DropdownMenuItem>
            ) : null}
            <DropdownMenuItem
              {...prefetchHandlers("/settings")}
              onSelect={go("/settings")}
              className="w-full flex-nowrap items-center min-h-[31px] gap-[3px] rounded-[9px] px-2 py-0 text-[#1c2321] focus:bg-[#f6f2ec] focus:text-[#1c2321] dark:text-[#edf2f0] dark:focus:bg-[#262b29] dark:focus:text-[#edf2f0] [&>svg]:h-[18px] [&>svg]:w-[18px]"
            >
              <Settings className="shrink-0 self-center text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
              <span className="min-w-0 flex-1 self-center">
                <span className="block truncate text-[12.5px] font-semibold leading-4">
                  {t("settings.redesign.nav.all", "كل الإعدادات")}
                </span>
                <span className="block truncate text-[10.5px] leading-[14px] text-[#71807a] dark:text-[#9aa7a1]">
                  {t("account.card.allSettingsSub", "المحل، القنوات، الفريق، الإشعارات")}
                </span>
              </span>
              {/* Same row, before the chevron, vertically centred,
                  never wrapping under the title/sub. */}
              <kbd
                dir="ltr"
                className="shrink-0 self-center whitespace-nowrap rounded border border-[#e3dbcd] bg-[#efe9dd] px-1 font-mono text-[10px] leading-4 text-[#71807a] dark:border-[#343b38] dark:bg-[#2b302d] dark:text-[#9aa7a1]"
              >
                Ctrl ,
              </kbd>
              <ChevronLeft
                className={cn("h-4 w-4 shrink-0 self-center text-[#71807a] dark:text-[#9aa7a1]", !isAr && "rotate-180")}
                aria-hidden="true"
              />
            </DropdownMenuItem>
          </div>

          {/* 4) Preferences — the existing theme/language behaviour */}
          <div className={cn(HAIRLINE, SECTION)}>
            <div className="flex min-h-[29px] items-center gap-[3px] px-1">
              <span className="flex w-[70px] shrink-0 items-center gap-[3px] text-[12px] font-semibold">
                {theme === "dark" ? (
                  <Moon className="h-4 w-4 text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
                ) : (
                  <Sun className="h-4 w-4 text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
                )}
                {t("appearance.theme")}
              </span>
              <Segmented
                label={t("appearance.theme")}
                value={theme}
                onChange={setTheme}
                options={["system", "light", "dark"].map((option) => ({
                  value: option,
                  label: t(`appearance.theme.${option}`),
                }))}
              />
            </div>
            <div className="flex min-h-[29px] items-center gap-[3px] px-1">
              <span className="flex w-[70px] shrink-0 items-center gap-[3px] text-[12px] font-semibold">
                <Languages className="h-4 w-4 text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
                {t("account.card.language", "اللغة")}
              </span>
              <Segmented
                label={t("appearance.language")}
                value={lang}
                onChange={setLang}
                options={[
                  { value: "ar", label: t("appearance.language.ar") },
                  { value: "en", label: "English" },
                ]}
              />
            </div>
          </div>

          {/* 5) Sign out */}
          <div className={cn(HAIRLINE, "px-[7px] py-1")}>
            <DropdownMenuItem
              disabled={loggingOut}
              onSelect={(event) => {
                event.preventDefault();
                void handleLogout();
              }}
              className="w-full flex-nowrap min-h-[31px] gap-[3px] rounded-[9px] px-2 py-0 text-[13px] font-bold text-[#cf3f3f] focus:bg-[#fbeeee] focus:text-[#cf3f3f] dark:text-[#ff7a6e] dark:focus:bg-[#3a2320] dark:focus:text-[#ff7a6e] [&>svg]:h-4 [&>svg]:w-4"
            >
              {loggingOut ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <LogOut aria-hidden="true" />
              )}
              <span>{t(loggingOut ? "account.signingOut" : "account.signOut")}</span>
            </DropdownMenuItem>
          </div>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={shortcutsOpen} onOpenChange={setShortcutsOpen}>
        <DialogContent className="max-w-sm" dir={isAr ? "rtl" : "ltr"}>
          <DialogHeader>
            <DialogTitle>{t("help.shortcuts.title")}</DialogTitle>
          </DialogHeader>
          <ul className="space-y-[3px]">
            {PROFILE_SHORTCUTS.map((shortcut) => (
              <li key={shortcut.labelKey} className="flex items-center justify-between gap-[3px] text-[13px]">
                <span>{t(shortcut.labelKey)}</span>
                <kbd
                  dir="ltr"
                  className="shrink-0 rounded-md border border-border bg-surface px-2 py-0.5 font-mono text-[11px]"
                >
                  {shortcut.keys}
                </kbd>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </>
  );
}
