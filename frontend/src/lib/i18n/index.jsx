import React, { createContext, useContext, useState, useCallback, useMemo, useEffect } from "react";
import en from "./en";
import ar from "./ar";

const DICTS = { en, ar };
const STORAGE_KEY = "salesos.lang";

const I18nContext = createContext(null);

/** @param {object} props
 *  @param {string} [props.forceLang] pin the content language for a subtree. The assistant uses
 *  this: the model answers in the shop's language (Arabic), so an English shell around an Arabic
 *  answer reads as two products on one screen (Nielsen Norman heuristic #2, match between the
 *  system and the real world). A pinned subtree never writes the stored preference.
 */
export function I18nProvider({ children, forceLang }) {
  const [storedLang, setStoredLang] = useState(() => {
    if (typeof window === "undefined") return "en";
    return localStorage.getItem(STORAGE_KEY) || "en";
  });
  const lang = forceLang || storedLang;
  const setLang = useCallback((next) => {
    if (!forceLang) setStoredLang(next);
  }, [forceLang]);

  useEffect(() => {
    if (forceLang) return;
    localStorage.setItem(STORAGE_KEY, lang);
    document.documentElement.setAttribute("data-lang", lang);
    // The document language follows the UI language too: native date/time
    // inputs render in it, and screen readers announce content in it.
    // (index.html hardcodes lang="ar", which was wrong for an English UI.)
    document.documentElement.setAttribute("lang", lang);
    // Layout direction is ALWAYS LTR by product decision. Only content language changes.
    document.documentElement.setAttribute("dir", "ltr");
  }, [lang, forceLang]);

  const t = useCallback(
    (key, varsOrFallback) => {
      const dict = DICTS[lang] || en;
      let str = dict[key] ?? en[key];
      if (str == null) {
        // fallback: either a plain string, or a vars object with a _fallback key
        if (varsOrFallback && typeof varsOrFallback === "object" && "_fallback" in varsOrFallback) {
          str = varsOrFallback._fallback;
        } else if (typeof varsOrFallback === "string") {
          str = varsOrFallback;
        } else {
          str = key;
        }
      }
      if (varsOrFallback && typeof varsOrFallback === "object") {
        str = str.replace(/\{(\w+)\}/g, (_, k2) => (varsOrFallback[k2] != null ? String(varsOrFallback[k2]) : `{${k2}}`));
      }
      return str;
    },
    [lang]
  );

  const value = useMemo(() => ({ lang, setLang, t }), [lang, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used within I18nProvider");
  return ctx;
}

export function useT() {
  return useI18n().t;
}

/** Translator that survives without a provider.
 *
 *  Some screens are rendered on their own (the call screen is portalled outside the page tree
 *  and tested without a provider). Throwing there turned a missing provider into a blank
 *  screen, so this returns the caller's own text when there is no dictionary around.
 */
export function useOptionalT() {
  const ctx = useContext(I18nContext);
  return useCallback(
    (key, fallback) => {
      if (!ctx) return typeof fallback === "string" ? fallback : key;
      return ctx.t(key, fallback);
    },
    [ctx],
  );
}

/** The active language, or a default when there is no provider around. */
export function useOptionalLang(fallback = "ar") {
  const ctx = useContext(I18nContext);
  return ctx?.lang ?? fallback;
}

export function useTranslation() {
  const { t, lang } = useI18n();
  return { t, i18n: { language: lang }, lang };
}
