import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronDown, Plus, Check } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { useOptionalLang } from "@/lib/i18n";
import { activeApp, userApps } from "@/lib/apps";
import { VerticalIcon } from "@/components/auth/VerticalCardGrid";
import { cn } from "@/lib/utils";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * The sidebar app switcher — always visible at the top of the sidebar
 * (design §3): the current app's name + icon + a dropdown arrow. One
 * click on another app switches to it — NEVER a logout. "+ new app"
 * re-runs signup steps 2–3 only.
 *
 * A plain useState dropdown on purpose (not Radix): the switcher must
 * work from the collapsed sidebar too, and stay testable without a
 * portal. The account menu below it keeps its Radix dropdown.
 */
export default function AppSwitcher({ collapsed = false }) {
  const { user, switchApp } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  // Dashboard language (salesos.lang via I18nProvider), not the
  // marketing locale key — they diverge once language changes in settings.
  const locale = useOptionalLang("ar") === "en" ? "en" : "ar";

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => { if (event.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);


  const apps = userApps(user);
  const current = activeApp(user) || apps[0] || null;
  if (!current) return null;

  const verticalIcon = (app) => {
    if (app.vertical === "apparel") return "shirt";
    if (app.vertical === "restaurant") return "utensils";
    if (app.vertical === "pharmacy") return "pill";
    if (app.vertical === "retail") return "shopping-bag";
    if (app.vertical === "shoes") return "footprints";
    return "store";
  };

  const choose = (app) => {
    setOpen(false);
    if (app.id !== current.id) void switchApp(app);
  };

  return (
    <div className="relative shrink-0 border-b border-sidebar-border px-3 py-2.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={tx(c("تغيير التطبيق", "Switch app"), locale)}
        title={collapsed ? current.name : undefined}
        className={cn(
          "flex w-full items-center rounded-xl border border-sidebar-border/60 bg-sidebar/50 transition-colors hover:bg-sidebar-accent",
          collapsed ? "justify-center p-1.5" : "gap-2.5 px-2.5 py-2",
        )}
      >
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary" aria-hidden="true">
          <VerticalIcon icon={verticalIcon(current)} className="h-4 w-4" />
        </span>
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1 text-start">
              <span className="block truncate text-[13px] font-semibold text-foreground" dir="auto">{current.name}</span>
              <span className="block truncate text-[11px] text-muted-foreground" dir="auto">
                {current.vertical === "apparel"
                  ? tx(c("تطبيق ملابس", "Apparel app"), locale)
                  : current.vertical === "restaurant"
                    ? tx(c("تطبيق مطعم", "Restaurant app"), locale)
                    : current.vertical === "pharmacy"
                      ? tx(c("تطبيق صيدلية", "Pharmacy app"), locale)
                      : current.vertical === "shoes"
                      ? tx(c("تطبيق أحذية", "Shoes app"), locale)
                      : current.vertical === "retail"
                        ? tx(c("تطبيق تجارة عامة", "Retail app"), locale)
                        : tx(c("تطبيق", "App"), locale)}
              </span>
            </span>
            <ChevronDown className={cn("h-4 w-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} aria-hidden="true" />
          </>
        )}
      </button>

      {open && (
        <>
          <button
            type="button"
            tabIndex={-1}
            aria-hidden="true"
            className="fixed inset-0 z-40 cursor-default"
            onClick={() => setOpen(false)}
          />
          <div className="absolute start-3 end-3 top-full z-50 mt-1 overflow-hidden rounded-xl border border-border bg-card shadow-2xl">
            <div className="px-3 pb-1 pt-2.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground" dir="auto">
              {tx(c("تطبيقاتك", "Your apps"), locale)}
            </div>
            {apps.map((app) => (
              <button
                key={app.id}
                type="button"
                onClick={() => choose(app)}
                className="flex w-full items-center gap-2.5 px-3 py-2 text-start text-[13px] transition-colors hover:bg-sidebar-accent"
              >
                <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-primary/10 text-primary" aria-hidden="true">
                  <VerticalIcon icon={verticalIcon(app)} className="h-3.5 w-3.5" />
                </span>
                <span className="min-w-0 flex-1 truncate font-medium" dir="auto">{app.name}</span>
                {app.id === current.id && <Check className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />}
              </button>
            ))}
            <div className="my-1 border-t border-border" />
            <button
              type="button"
              onClick={() => { setOpen(false); navigate("/apps/new"); }}
              className="flex w-full items-center gap-2.5 px-3 py-2.5 text-start text-[13px] font-medium text-primary transition-colors hover:bg-sidebar-accent"
            >
              <Plus className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span dir="auto">{tx(c("+ تطبيق جديد", "+ New app"), locale)}</span>
            </button>
          </div>
        </>
      )}
    </div>
  );
}
