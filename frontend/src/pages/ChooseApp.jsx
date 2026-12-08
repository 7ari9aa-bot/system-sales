import React, { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Plus, Store } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { userApps } from "@/lib/apps";
import { resolveReturnTo } from "@/lib/authReturnTo";
import AuthLayout from "@/components/AuthLayout";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * The one-click app choice screen — shown ONLY when the sign-in cannot
 * know which app to open: several apps and no last app (a new device).
 * One click enters; there is no form, no question, no password. The
 * returnTo the sign-in carried survives the picker.
 */
export default function ChooseApp() {
  const { user, switchApp } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const returnTo = resolveReturnTo(searchParams.get("returnTo"));
  const locale = (() => { try { return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar" } catch { return "ar" } })();
  const apps = userApps(user);
  const [enteringId, setEnteringId] = useState(null);

  const enter = async (app) => {
    if (enteringId) return;
    setEnteringId(app.id);
    try {
      await switchApp(app, returnTo);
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
      {apps.length === 0 && (
        <p className="rounded-xl border border-border bg-muted/50 p-3 text-[12.5px] leading-relaxed text-muted-foreground" role="status" dir="auto">
          {tx(c("لسه مفيش تطبيق على حسابك — أنشئ أول تطبيق لمحلك.", "No app on your account yet — create your shop's first app."), locale)}
        </p>
      )}
      <div className="space-y-2">
        {apps.map((app) => (
          <button
            key={app.id}
            type="button"
            onClick={() => void enter(app)}
            disabled={enteringId !== null}
            className="flex w-full items-center gap-3 rounded-xl border border-border bg-background px-4 py-3.5 text-start transition-colors hover:border-primary hover:bg-primary/5"
          >
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-primary/10 text-primary" aria-hidden="true">
              <Store className="h-5 w-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-bold" dir="auto">{app.name || app.id}</span>
              <span className="block text-[11.5px] text-muted-foreground" dir="auto">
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
              </span>
            </span>
          </button>
        ))}
      </div>
      <button
        type="button"
        onClick={() => navigate("/apps/new")}
        className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-border px-4 py-3 text-sm font-medium text-muted-foreground transition-colors hover:border-primary hover:text-primary"
      >
        <Plus className="h-4 w-4" aria-hidden="true" />
        {tx(c("+ تطبيق جديد", "+ New app"), locale)}
      </button>
      <Link to="/login" className="auth-link inline-flex mt-4">
        {tx(c("رجوع لتسجيل الدخول", "Back to sign in"), locale)}
      </Link>
    </AuthLayout>
  );
}
