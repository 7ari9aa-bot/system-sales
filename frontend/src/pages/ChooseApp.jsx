import React, { useState } from "react";
import { useAuthLocale } from "@/lib/authLocale";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Plus, Store, Shirt, ShoppingBag, Footprints, UtensilsCrossed, Pill, Loader2 } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { userApps } from "@/lib/apps";
import { resolveReturnTo } from "@/lib/authReturnTo";
import AuthLayout from "@/components/AuthLayout";
import { DsButton, Notice } from "@/components/ds";
import { DASH_FOCUS } from "@/components/dashboard/DashCard";
import "@/components/ds/ds.css";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * The one-click app choice screen — shown ONLY when the sign-in cannot
 * know which app to open: several apps and no last app (a new device).
 * One click enters; there is no form, no question, no password. The
 * returnTo the sign-in carried survives the picker.
 */
const VERTICAL_ICONS = {
  apparel: Shirt, retail: ShoppingBag, shoes: Footprints,
  restaurant: UtensilsCrossed, pharmacy: Pill,
};

export default function ChooseApp() {
  const { user, switchApp, logout, isLoadingAuth: authLoading } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const returnTo = resolveReturnTo(searchParams.get("returnTo"));
  const locale = useAuthLocale();
  const apps = userApps(user);
  const [enteringId, setEnteringId] = useState(null);
  const [enterError, setEnterError] = useState("");

  const enter = async (app) => {
    if (enteringId) return;
    setEnteringId(app.id);
    setEnterError("");
    try {
      await switchApp(app, returnTo);
    } catch {
      setEnterError(tx(c("تعذّر الدخول إلى التطبيق الآن. حاول مرة أخرى.", "Couldn't enter that app right now. Try again."), locale));
    } finally {
      setEnteringId(null);
    }
  };

  return (
    <AuthLayout
      icon={Store}
      title={tx(c("اختر تطبيقك", "Choose your app"), locale)}
      subtitle={tx(c("اختر التطبيق الذي تريد الدخول إليه — ضغطة واحدة.", "Pick the app to enter — one click."), locale)}
    >
      {enterError && <div className="mb-4"><Notice tone="danger">{enterError}</Notice></div>}
      {(authLoading || !user) && (
        <div className="space-y-4" role="status" aria-busy="true" aria-label={tx(c("جارٍ تحميل تطبيقاتك…", "Loading your apps…"), locale)}>
          {[0, 1].map((i) => (
            <div key={i} className="ds-card flex items-center gap-3 px-4 py-3">
              <span className="ds-skeleton h-10 w-10 rounded-full" />
              <span className="ds-skeleton h-3.5 w-32" />
            </div>
          ))}
        </div>
      )}
      {user && !authLoading && apps.length === 0 && (
        <div className="mb-4">
          <Notice tone="info">{tx(c("لا يوجد تطبيق على حسابك بعد — أنشئ أول تطبيق لمتجرك.", "No app on your account yet — create your shop's first app."), locale)}</Notice>
        </div>
      )}
      <div className="space-y-4">
        {apps.map((app) => (
          <button
            key={app.id}
            type="button"
            onClick={() => void enter(app)}
            disabled={enteringId !== null}
            aria-busy={enteringId === app.id || undefined}
            className={`ds-card flex w-full items-center gap-3 px-4 py-3 text-start transition-colors hover:bg-[var(--ds-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-60 ${DASH_FOCUS}`}
          >
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]" aria-hidden="true">
              {enteringId === app.id
                ? <Loader2 className="h-5 w-5 animate-spin" />
                : (() => { const Icon = VERTICAL_ICONS[app.vertical] || Store; return <Icon className="h-5 w-5" />; })()}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-bold" dir="auto" title={app.name || app.id}>{app.name || app.id}</span>
              <span className="block text-[12px] text-[var(--ds-ink-muted)]" dir="auto">
                {app.vertical === "apparel"
                  ? tx(c("تطبيق ملابس", "Apparel app"), locale)
                  : app.vertical === "restaurant"
                    ? tx(c("تطبيق مطعم", "Restaurant app"), locale)
                    : app.vertical === "pharmacy"
                      ? tx(c("تطبيق صيدلية", "Pharmacy app"), locale)
                      : app.vertical === "shoes"
                        ? tx(c("تطبيق أحذية", "Shoes app"), locale)
                        : app.vertical === "retail"
                        ? tx(c("تطبيق تجارة عامة", "Retail app"), locale)
                        : tx(c("تطبيق", "App"), locale)}
                {app.role_code ? ` · ${app.role_code}` : ""}
                {app.last_used_at ? tx(c(" · آخر استخدام معروف", " · previously used"), locale) : ""}
              </span>
            </span>
          </button>
        ))}
      </div>
      <DsButton variant="secondary" size="lg" onClick={() => navigate("/apps/new")} className="mt-4 w-full border-dashed">
        <Plus className="h-4 w-4" aria-hidden="true" />
        {tx(c("تطبيق جديد", "New app"), locale)}
      </DsButton>
      <DsButton
        variant="ghost"
        className="mt-2"
        onClick={async () => { await logout(); navigate("/login"); }}
      >
        {tx(c("تسجيل الخروج", "Sign out"), locale)}
      </DsButton>
    </AuthLayout>
  );
}
