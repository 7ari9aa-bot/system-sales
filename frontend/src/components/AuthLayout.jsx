import React, { useState, useEffect } from "react";
import AuthArtPanel from "@/components/AuthArtPanel";
import { setAuthLocale, useAuthLocale } from "@/lib/authLocale";

export default function AuthLayout({ icon: Icon, title, subtitle, footer, children }) {
  // The switch writes the ONE locale store (lib/authLocale): the form, the
  // art panel and every other surface re-render together and a reload keeps
  // the choice (deep-audit A01 — it used to flip only this component).
  const locale = useAuthLocale();
  const [theme] = useState(() => {
    try { const s = window.localStorage.getItem("fh_theme"); if (s) return s; return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light" } catch { return "light" }
  });

  useEffect(() => {
    document.documentElement.lang = locale;
    // Page direction is an intentional product choice (frontend/AGENTS.md):
    // the frame stays LTR, text runs carry dir="auto".
    document.documentElement.dir = "ltr";
  }, [locale, theme]);

  return (
    <div className={`app ${theme === "dark" ? "theme-dark" : ""}`} data-theme={theme} data-lang={locale}>
      <div className="auth-split">
        <AuthArtPanel locale={locale} />
        <div className="auth-form-side">
          <button
            type="button"
            className="auth-lang-switch"
            aria-label={locale === "ar" ? "Switch to English" : "التبديل إلى العربية"}
            onClick={() => setAuthLocale(locale === "ar" ? "en" : "ar")}
          >
            {locale === "ar" ? "EN" : "عربي"}
          </button>
          <div className="auth-form-inner">
            <a className="auth-brand-mobile" href={`/eg/${locale}`}>
              <img src="/fihrist-mark.svg" alt="" />
              <span>FIHRIST</span>
            </a>
            {Icon && (
              <div className="auth-icon-wrap">
                <div className="auth-icon"><Icon size={22} /></div>
              </div>
            )}
            {title && <h1 className="auth-title" dir="auto">{title}</h1>}
            {subtitle && <p className="auth-subtitle" dir="auto">{subtitle}</p>}
            {children}
            {footer && <p className="auth-footer" dir="auto">{footer}</p>}
          </div>
        </div>
      </div>
    </div>
  );
}
