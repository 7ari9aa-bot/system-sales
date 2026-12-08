import React from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Check } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { useOptionalLang } from "@/lib/i18n";
import { activeApp, userApps } from "@/lib/apps";
import { VerticalIcon } from "@/components/auth/VerticalCardGrid";
import {
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

const VERTICAL_LABELS = {
  apparel: c("تطبيق ملابس", "Apparel app"),
  restaurant: c("تطبيق مطعم", "Restaurant app"),
  pharmacy: c("تطبيق صيدلية", "Pharmacy app"),
  shoes: c("تطبيق أحذية", "Shoes app"),
  retail: c("تطبيق تجارة عامة", "Retail app"),
};

const VERTICAL_ICONS = {
  apparel: "shirt",
  restaurant: "utensils",
  pharmacy: "pill",
  retail: "shopping-bag",
  shoes: "footprints",
};

/**
 * The app switcher — a section INSIDE the profile/account card at the
 * bottom of the sidebar (HAMED, 2026-12-08: «حطي ده كمان في كارت
 * البروفايل»), the Slack/Notion/Linear pattern: workspace switching
 * lives in the profile menu, not as a standalone pill in the sidebar
 * body. One click on another app switches to it — NEVER a logout.
 * "+ new app" re-runs signup steps 2–3 only. The current app carries
 * the check.
 *
 * Rendered as real Radix menu items, so it inherits the profile card's
 * keyboard navigation, Escape handling and close-on-select.
 */
export default function AppSwitcher({ onNavigate } = {}) {
  const { user, switchApp } = useAuth();
  const navigate = useNavigate();
  // Dashboard language (salesos.lang via I18nProvider), not the
  // marketing locale key — they diverge once language changes in settings.
  const locale = useOptionalLang("ar") === "en" ? "en" : "ar";

  const apps = userApps(user);
  const current = activeApp(user) || apps[0] || null;
  if (!current) return null;

  const choose = (app) => {
    onNavigate?.();
    if (app.id !== current.id) void switchApp(app);
  };

  return (
    <>
      <DropdownMenuSeparator className="my-2" />
      <div
        className="px-2 pb-0.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground"
        dir="auto"
      >
        {tx(c("تطبيقاتك", "Your apps"), locale)}
      </div>
      {apps.map((app) => (
        <DropdownMenuItem
          key={app.id}
          onSelect={() => choose(app)}
          aria-current={app.id === current.id ? "true" : undefined}
          className="gap-2.5 text-[13px]"
        >
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-primary/10 text-primary" aria-hidden="true">
            <VerticalIcon icon={VERTICAL_ICONS[app.vertical] || "store"} className="h-3.5 w-3.5" />
          </span>
          <span className="min-w-0 flex-1 text-start">
            <span className="block truncate font-medium" dir="auto">{app.name}</span>
            <span className="block truncate text-[11px] text-muted-foreground" dir="auto">
              {tx(VERTICAL_LABELS[app.vertical] || c("تطبيق", "App"), locale)}
            </span>
          </span>
          {app.id === current.id && <Check className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />}
        </DropdownMenuItem>
      ))}
      <DropdownMenuItem
        onSelect={() => { onNavigate?.(); navigate("/apps/new"); }}
        className="gap-2.5 text-[13px] font-medium text-primary focus:text-primary"
      >
        <Plus className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span dir="auto">{tx(c("+ تطبيق جديد", "+ New app"), locale)}</span>
      </DropdownMenuItem>
    </>
  );
}
