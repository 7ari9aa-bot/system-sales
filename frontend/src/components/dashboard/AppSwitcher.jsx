import React from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Check, LayoutGrid } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { useOptionalLang, useT } from "@/lib/i18n";
import { activeApp, userApps } from "@/lib/apps";
import { cn } from "@/lib/utils";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

const VERTICAL_LABELS = {
  apparel: c("ملابس", "Apparel"),
  restaurant: c("مطعم", "Restaurant"),
  pharmacy: c("صيدلية", "Pharmacy"),
  shoes: c("أحذية", "Shoes"),
  retail: c("تجارة عامة", "Retail"),
};

/** The vertical's name: short («ملابس») for app rows, or the row form
 * («تطبيق ملابس») the trigger pill reads. Unknown verticals stay the
 * honest generic «تطبيق»/«App», never a guessed trade. */
export function verticalLabel(vertical, locale, short = false) {
  const label = VERTICAL_LABELS[vertical];
  if (!label) return tx(c("تطبيق", "App"), locale);
  if (short) return tx(label, locale);
  return locale === "en" ? `${tx(label, locale)} app` : `تطبيق ${tx(label, locale)}`;
}

/** How many apps the card lists before «كل التطبيقات» takes over.
 * The card never scrolls (HAMED's no-scroll condition), so a long app
 * list cannot grow it: current app + the next two, then one link to
 * the full choice screen (/choose-app). */
export const PROFILE_CARD_MAX_APPS = 3;

export function visibleProfileApps(apps, current) {
  if (apps.length <= PROFILE_CARD_MAX_APPS) return { visible: apps, overflow: false };
  const others = apps.filter((app) => app.id !== current.id);
  return { visible: [current, ...others.slice(0, PROFILE_CARD_MAX_APPS - 1)], overflow: true };
}

const ROW =
  "w-full flex-nowrap min-h-[32px] gap-[7px] rounded-[9px] px-1.5 py-px text-[#1c2321] dark:text-[#edf2f0]";
const TILE =
  "grid h-[25px] w-[25px] shrink-0 place-items-center rounded-[7px] bg-[#efe9dd] text-[12px] font-bold text-[#0b7a68] dark:bg-[#2b302d] dark:text-[#2fbfa3]";
const SUB = "text-[10.5px] leading-[14px] text-[#71807a] dark:text-[#9aa7a1]";

/**
 * The app switcher — a section INSIDE the profile card at the bottom
 * of the sidebar (HAMED, 2026-12-08; prototype fidelity 2026-12-09):
 * one click on another app switches to it — NEVER a logout — the
 * current app carries the check on a teal-soft row, the others read
 * «بدّل», and «تطبيق جديد» (dashed) re-runs signup steps 2–3 only.
 *
 * The plan chip is real-or-absent: the session carries no per-app
 * plan, so only the CURRENT app can show one, from the subscription
 * the card already read (ProfileCard passes `currentPlan`). Other
 * apps show no chip rather than an invented plan. `newAppSub` is the
 * real starter price/trial line the card resolved, or its honest
 * trial-only fallback.
 *
 * Rendered as real Radix menu items, so it inherits the profile
 * card's keyboard navigation, Escape handling and close-on-select.
 */
export default function AppSwitcher({ onNavigate, currentPlan = null, newAppSub = "" } = {}) {
  const { user, switchApp } = useAuth();
  const navigate = useNavigate();
  const t = useT();
  const locale = useOptionalLang("ar") === "en" ? "en" : "ar";

  const apps = userApps(user);
  const current = activeApp(user) || apps[0] || null;
  if (!current) return null;
  const { visible, overflow } = visibleProfileApps(apps, current);

  const choose = (app) => {
    onNavigate?.();
    if (app.id !== current.id) void switchApp(app);
  };

  return (
    <>
      <div className="px-1 pb-0.5 text-[10.5px] font-bold leading-4 text-[#71807a] dark:text-[#9aa7a1]">
        {t("account.card.apps", "تطبيقاتي — بدّل بضغطة واحدة")}
      </div>
      <div className="space-y-0.5">
        {visible.map((app) => {
          const isCurrent = app.id === current.id;
          return (
            <DropdownMenuItem
              key={app.id}
              onSelect={() => choose(app)}
              aria-current={isCurrent ? "true" : undefined}
              className={cn(
                ROW,
                isCurrent
                  ? "border border-[#0b7a68]/40 bg-[#e4f3ef] focus:bg-[#e4f3ef] focus:text-[#1c2321] dark:border-[#2fbfa3]/40 dark:bg-[#123730] dark:focus:bg-[#123730] dark:focus:text-[#edf2f0]"
                  : "border border-transparent focus:bg-[#f6f2ec] focus:text-[#1c2321] dark:focus:bg-[#262b29] dark:focus:text-[#edf2f0]",
              )}
            >
              <span aria-hidden="true" className={TILE}>
                {(app.name || "؟").trim().charAt(0) || "؟"}
              </span>
              <span className="min-w-0 flex-1 text-start">
                <span className="block truncate text-[12.5px] font-semibold leading-4" dir="auto">
                  {app.name}
                </span>
                <span className={cn("flex items-center gap-1", SUB)}>
                  <span className="truncate" dir="auto">
                    {verticalLabel(app.vertical, locale, true)}
                  </span>
                  {isCurrent && currentPlan?.label ? (
                    <span
                      className={cn(
                        "shrink-0 rounded-full px-1.5 py-px text-[9.5px] font-bold leading-[13px]",
                        currentPlan.code === "pro"
                          ? "bg-[#0b7a68] text-white dark:bg-[#2fbfa3] dark:text-[#10201c]"
                          : "bg-[#efe9dd] text-[#71807a] dark:bg-[#2b302d] dark:text-[#9aa7a1]",
                      )}
                    >
                      {currentPlan.label}
                    </span>
                  ) : null}
                </span>
              </span>
              {isCurrent ? (
                <Check className="h-4 w-4 shrink-0 text-[#0b7a68] dark:text-[#2fbfa3]" aria-hidden="true" />
              ) : (
                <span className="shrink-0 text-[11px] font-semibold text-[#0b7a68] dark:text-[#2fbfa3]">
                  {t("account.card.switch", "بدّل")}
                </span>
              )}
            </DropdownMenuItem>
          );
        })}
        {overflow ? (
          <DropdownMenuItem
            onSelect={() => {
              onNavigate?.();
              navigate("/choose-app");
            }}
            className={cn(
              ROW,
              "border border-transparent focus:bg-[#f6f2ec] focus:text-[#1c2321] dark:focus:bg-[#262b29] dark:focus:text-[#edf2f0]",
            )}
          >
            <span aria-hidden="true" className={TILE}>
              <LayoutGrid className="h-3.5 w-3.5" />
            </span>
            <span className="min-w-0 flex-1 text-start">
              <span className="block truncate text-[12.5px] font-semibold leading-4">
                {t("account.card.allApps", "كل التطبيقات")}
              </span>
              <span className={cn("block truncate", SUB)}>
                {t("account.card.allAppsSub", { count: apps.length })}
              </span>
            </span>
          </DropdownMenuItem>
        ) : null}
        <DropdownMenuItem
          onSelect={() => {
            onNavigate?.();
            navigate("/apps/new");
          }}
          className={cn(
            ROW,
            "border border-dashed border-[#c9bfa8] text-[#0b7a68] focus:bg-[#f6f2ec] focus:text-[#0b7a68] dark:border-[#3d4541] dark:text-[#2fbfa3] dark:focus:bg-[#262b29] dark:focus:text-[#2fbfa3]",
          )}
        >
          <span aria-hidden="true" className={cn(TILE, "bg-[#e4f3ef] dark:bg-[#123730]")}>
            <Plus className="h-3.5 w-3.5" />
          </span>
          <span className="min-w-0 flex-1 overflow-hidden text-start">
            <span className="block truncate text-[12.5px] font-semibold leading-4">
              {t("account.card.newApp", "تطبيق جديد")}
            </span>
            {newAppSub ? (
              <span
                title={newAppSub}
                className={cn("block max-w-full truncate", SUB)}
              >
                {newAppSub}
              </span>
            ) : null}
          </span>
        </DropdownMenuItem>
      </div>
    </>
  );
}
