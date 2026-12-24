import React, { createContext, useContext, useState, useCallback, useMemo, useEffect } from "react";
import { getAuthLocale, setAuthLocale } from "@/lib/authLocale";

/**
 * Dictionaries load per language (site-speed round, 2026-12-08).
 *
 * Both dictionaries used to be statically imported, so every visitor
 * downloaded and parsed Arabic AND English (~344KB raw / ~90KB brotli)
 * whichever language they read. Now each dictionary is its own lazy chunk:
 * main.jsx awaits the active language before first render, the other only
 * downloads if the owner switches language or a subtree pins it
 * (forceLang). index.html preloads the active chunk in parallel with the
 * entry bundle via the build-emitted /dict-preload.js, so the await costs
 * no extra round trip on first visit and nothing on repeat visits
 * (immutable asset cache). No top-level await here: it made Rolldown
 * resplit the entry graph into ~100 tiny initial chunks (measured).
 *
 * Tests preload both via src/test-setup.js: suites render providers
 * synchronously (renderToStaticMarkup, forceLang="ar") and must see real
 * strings, not fallbacks.
 */
const LOADERS = {
  en: () => import("./en"),
  ar: () => import("./ar"),
};
const DICTS = {};
const pending = {};

export function loadDictionary(lang) {
  if (DICTS[lang]) return Promise.resolve(DICTS[lang]);
  if (!LOADERS[lang]) return Promise.resolve(null);
  pending[lang] ??= LOADERS[lang]()
    .then((mod) => {
      DICTS[lang] = mod.default;
      return DICTS[lang];
    })
    .catch((err) => {
      // A failed chunk fetch (stale shell after a deploy) must not poison
      // the session: clear the rejected promise so a retry can succeed
      // instead of replaying the same "Failed to fetch" forever.
      delete pending[lang];
      throw err;
    });
  return pending[lang];
}

/** Languages whose dictionary is already in memory (test/diagnostic seam). */
export function loadedLanguages() {
  return Object.keys(DICTS).sort();
}

const STORAGE_KEY = "salesos.lang";

export function initialLang() {
  if (typeof window === "undefined") return "en";
  // One locale store: a language chosen on the auth/marketing pages is the
  // dashboard's language too (deep-audit A15). Only a browser that never
  // chose anywhere keeps the old English dashboard default.
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "ar" || stored === "en") return stored;
    if (localStorage.getItem("fh_locale") || localStorage.getItem("fihrist.locale")) {
      return getAuthLocale();
    }
  } catch {
    /* storage unavailable: fall through to the browser language */
  }
  // First visit (nothing stored): an Arabic browser gets the Arabic UI —
  // and /dict-preload.js applies the SAME rule, so the preloaded
  // dictionary is always the one first render waits for. The old
  // default-"en" on both sides preloaded the English dictionary for
  // Arabic first visits and then rendered English at them.
  const nav = typeof navigator !== "undefined" ? navigator.language || "" : "";
  return nav.toLowerCase().startsWith("ar") ? "ar" : "en";
}

const I18nContext = createContext(null);

/** @param {object} props
 *  @param {string} [props.forceLang] pin the content language for a subtree. The assistant uses
 *  this: the model answers in the shop's language (Arabic), so an English shell around an Arabic
 *  answer reads as two products on one screen (Nielsen Norman heuristic #2, match between the
 *  system and the real world). A pinned subtree never writes the stored preference.
 */
export function I18nProvider({ children, forceLang }) {
  const [storedLang, setStoredLang] = useState(initialLang);
  const lang = forceLang || storedLang;
  // Bumped when a dictionary arrives after first render (language switch or
  // a forceLang subtree whose dictionary was not the boot language), so t()
  // re-reads DICTS instead of serving fallbacks forever.
  const [dictVersion, setDictVersion] = useState(0);

  useEffect(() => {
    if (DICTS[lang]) return;
    let alive = true;
    loadDictionary(lang)
      .then(() => {
        if (alive) setDictVersion((v) => v + 1);
      })
      .catch(() => {
        /* fallbacks render; a later switch retries the fetch */
      });
    return () => {
      alive = false;
    };
  }, [lang]);

  const setLang = useCallback((next) => {
    if (forceLang) return;
    // Switch only once the dictionary is in memory: flipping first would
    // flash fallback strings (or the other language) across the whole UI.
    if (DICTS[next]) {
      setStoredLang(next);
    } else {
      loadDictionary(next)
        .then(() => setStoredLang(next))
        .catch(() => {
          /* stay on the current language; retry stays possible */
        });
    }
  }, [forceLang]);

  // Sync the document language DURING render, before children format
  // anything: free-function formatters (regional.formatCurrency) read
  // data-lang, and an effect-only write meant the first English dashboard
  // render — and the first render after a language switch — still saw the
  // previous language and wrote Arabic currency labels (ج.م / دولار) that
  // no later render corrected (live-review round 2).
  if (!forceLang && typeof document !== "undefined") {
    document.documentElement.setAttribute("data-lang", lang);
    document.documentElement.setAttribute("lang", lang);
    document.documentElement.setAttribute("dir", "ltr");
  }

  useEffect(() => {
    if (forceLang) return;
    setAuthLocale(lang);
    document.documentElement.setAttribute("data-lang", lang);
    // The document language follows the UI language too: native date/time
    // inputs render in it, and screen readers announce content in it.
    // (index.html hardcodes lang="ar", which was wrong for an English UI.)
    document.documentElement.setAttribute("lang", lang);
    // Layout direction is ALWAYS LTR by product decision. Only content language changes.
    document.documentElement.setAttribute("dir", "ltr");
    // index.html's static <title> is Arabic; the app tab title follows the
    // UI language too (marketing pages set their own route titles).
    document.title =
      lang === "ar"
        ? "FIHRIST | نظام تشغيل المبيعات الذكي"
        : "FIHRIST | Sales Operating System for Stores";
  }, [lang, forceLang]);

  const t = useCallback(
    (key, varsOrFallback) => {
      const dict = DICTS[lang] || DICTS.en || {};
      let str = dict[key] ?? DICTS.en?.[key];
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
    // dictVersion: a dictionary landing after first render must produce a
    // new t identity or consumers keep the fallback strings they first drew.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [lang, dictVersion]
  );

  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used within I18nProvider");
  return ctx;
}

/** Translate outside a provider (ChannelChat renders with a lang prop and
 * no I18nProvider in its fidelity tests). Uses the already-loaded
 * dictionaries; the app preloads the active language before first render
 * and tests preload both. */
export function translate(lang, key, varsOrFallback) {
  const dict = DICTS[lang] || DICTS.en || {};
  let str = dict[key] ?? DICTS.en?.[key];
  if (str == null) {
    str = typeof varsOrFallback === "string" ? varsOrFallback : key;
  }
  if (varsOrFallback && typeof varsOrFallback === "object") {
    str = str.replace(/\{(\w+)\}/g, (_, k2) =>
      varsOrFallback[k2] != null ? String(varsOrFallback[k2]) : `{${k2}}`
    );
  }
  return str;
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
      if (!ctx) {
        if (typeof fallback === "string") return fallback;
        // Vars form: the caller's _fallback is its own-language template.
        if (fallback && typeof fallback === "object" && "_fallback" in fallback) {
          return fallback._fallback.replace(/\{(\w+)\}/g, (_, k) => (fallback[k] != null ? String(fallback[k]) : `{${k}}`));
        }
        return key;
      }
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
