import { useEffect, useState } from "react";

/**
 * ONE locale store for marketing, auth and the dashboard (deep-audit A01/A15).
 *
 * Three keys grew independently — `fh_locale` (auth pages), `fihrist.locale`
 * (marketing i18n) and `salesos.lang` (dashboard i18n) — so the auth language
 * button flipped only the art panel, and a dashboard set to English could
 * land on an Arabic /setup. Every reader/writer now goes through here: a
 * write updates all three keys and broadcasts, so any mounted page
 * re-renders in the new language immediately and a reload keeps it.
 */
export const LOCALE_KEYS = ["fh_locale", "fihrist.locale", "salesos.lang"];
export const LOCALE_EVENT = "fh-locale-change";

const normalise = (value) =>
  typeof value === "string" && value.toLowerCase().startsWith("en") ? "en" : "ar";

export function getAuthLocale() {
  try {
    for (const key of LOCALE_KEYS) {
      const value = window.localStorage.getItem(key);
      if (value) return normalise(value);
    }
  } catch {
    /* storage unavailable (private mode): Arabic default */
  }
  return "ar";
}

export function setAuthLocale(next) {
  const locale = normalise(next);
  try {
    for (const key of LOCALE_KEYS) window.localStorage.setItem(key, locale);
  } catch {
    /* the broadcast below still switches the mounted page */
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(LOCALE_EVENT, { detail: { locale } }));
  }
  return locale;
}

/** Reactive locale for auth/dashboard-entry pages (no provider needed). */
export function useAuthLocale() {
  const [locale, setLocale] = useState(getAuthLocale);
  useEffect(() => {
    const onChange = (event) => setLocale(normalise(event.detail?.locale));
    const onStorage = () => setLocale(getAuthLocale());
    window.addEventListener(LOCALE_EVENT, onChange);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(LOCALE_EVENT, onChange);
      window.removeEventListener("storage", onStorage);
    };
  }, []);
  return locale;
}
