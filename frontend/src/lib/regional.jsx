import React, { createContext, useContext, useState, useMemo, useEffect } from "react";
import { useOptionalLang } from "./i18n";

// Country / market profiles. Designed so adding a country is a configuration,
// not a redesign. Currency is part of the regional profile, not the UI language.
export const COUNTRIES = {
  EG: {
    code: "EG",
    name: "Egypt",
    nameAr: "مصر",
    currency: "EGP",
    currencyName: "Egyptian Pound",
    currencyNameAr: "الجنيه المصري",
    timezone: "Africa/Cairo",
    weekStart: "saturday",
    phoneCode: "+20",
    dateLocale: "en-GB",
  },
  SA: {
    code: "SA",
    name: "Saudi Arabia",
    nameAr: "السعودية",
    currency: "SAR",
    currencyName: "Saudi Riyal",
    currencyNameAr: "الريال السعودي",
    timezone: "Asia/Riyadh",
    weekStart: "sunday",
    phoneCode: "+966",
    dateLocale: "en-GB",
  },
  AE: {
    code: "AE",
    name: "United Arab Emirates",
    nameAr: "الإمارات",
    currency: "AED",
    currencyName: "UAE Dirham",
    currencyNameAr: "الدرهم الإماراتي",
    timezone: "Asia/Dubai",
    weekStart: "sunday",
    phoneCode: "+971",
    dateLocale: "en-GB",
  },
  QA: {
    code: "QA",
    name: "Qatar",
    nameAr: "قطر",
    currency: "QAR",
    currencyName: "Qatari Riyal",
    currencyNameAr: "الريال القطري",
    timezone: "Asia/Qatar",
    weekStart: "sunday",
    phoneCode: "+974",
    dateLocale: "en-GB",
  },
  KW: {
    code: "KW",
    name: "Kuwait",
    nameAr: "الكويت",
    currency: "KWD",
    currencyName: "Kuwaiti Dinar",
    currencyNameAr: "الدينار الكويتي",
    timezone: "Asia/Kuwait",
    weekStart: "sunday",
    phoneCode: "+965",
    dateLocale: "en-GB",
  },
  JO: {
    code: "JO",
    name: "Jordan",
    nameAr: "الأردن",
    currency: "JOD",
    currencyName: "Jordanian Dinar",
    currencyNameAr: "الدينار الأردني",
    timezone: "Asia/Amman",
    weekStart: "saturday",
    phoneCode: "+962",
    dateLocale: "en-GB",
  },
  MA: {
    code: "MA",
    name: "Morocco",
    nameAr: "المغرب",
    currency: "MAD",
    currencyName: "Moroccan Dirham",
    currencyNameAr: "الدرهم المغربي",
    timezone: "Africa/Casablanca",
    weekStart: "saturday",
    phoneCode: "+212",
    dateLocale: "en-GB",
  },
};

export const DEFAULT_COUNTRY_CODE = "EG";
const STORAGE_KEY = "salesos.country";

// Module-level active regional config so the free-function formatters stay
// usable from any component without prop-drilling. The provider keeps it in sync.
let activeCurrency = COUNTRIES[DEFAULT_COUNTRY_CODE].currency;
let activeLocale = COUNTRIES[DEFAULT_COUNTRY_CODE].dateLocale;
// The date locale follows the UI language, not the country: an Arabic screen must read
// "6 ديسمبر 2026", not "6 Dec 2026". Latin digits stay, so the layout is stable in
// both languages. It starts as the country's locale and the provider re-points it.
let activeDateLocale = COUNTRIES[DEFAULT_COUNTRY_CODE].dateLocale;

export function setRegionalConfig({ currency, dateLocale } = {}) {
  if (currency) activeCurrency = currency;
  if (dateLocale) {
    activeLocale = dateLocale;
    activeDateLocale = dateLocale;
  }
}

export function setDateLocale(locale) {
  if (locale) activeDateLocale = locale;
}

// Locale-aware currency formatter. No hardcoded symbols.
// Uses Latin digits for stable layout in both languages (LTR always).
// Intl's currency style joins code and amount with a non-breaking space
// ("EGP\u00A00"); a plain space is emitted instead, so the amount reads
// as "EGP 0" wherever the text is copied, searched or flattened.
/** The sign an Arabic screen writes beside an amount, per currency code.
 *  Intl in en-GB writes the ISO code ("EGP 0", "US$0.00") — raw English on an
 *  Arabic dashboard (UX pass part 2, finding 13). The cashier already writes
 *  "110.00 ج.م"; the dashboard now writes the same. Unknown codes fall back
 *  to the code itself rather than inventing a sign. */
export const ARABIC_CURRENCY_LABELS = Object.freeze({
  EGP: "ج.م",
  SAR: "ر.س",
  AED: "د.إ",
  KWD: "د.ك",
  QAR: "ر.ق",
  JOD: "د.أ",
  MAD: "د.م.",
  USD: "دولار",
});

/**
 * The UI language for free-function formatters. Order matters (live-review
 * round 2): index.html hardcodes lang="ar", and the provider only wrote
 * data-lang in an effect — after the dashboard's first render — so an
 * English dashboard formatted money as "0 ج.م" / "0.00 دولار" and never
 * re-rendered to fix it. data-lang (provider, now synced during render)
 * wins, then the stored preference, then the document lang.
 */
function uiLang() {
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    const dataLang = typeof root?.getAttribute === "function" ? root.getAttribute("data-lang") : "";
    if (dataLang) return dataLang;
    try {
      const stored = typeof localStorage !== "undefined" ? localStorage.getItem("salesos.lang") : "";
      if (stored) return stored;
    } catch { /* storage unavailable */ }
    if (root?.lang) return root.lang;
  }
  return activeDateLocale;
}

function uiIsArabic() {
  return uiLang().startsWith("ar");
}

export function formatCurrency(n, compact = false, currency = activeCurrency) {
  const opts = compact
    ? { notation: "compact", maximumFractionDigits: 1 }
    : { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 };
  if (uiIsArabic()) {
    const label = ARABIC_CURRENCY_LABELS[String(currency).toUpperCase()] || currency;
    // USD spend is fractional cents the owner is billed for: keep two places
    // even at zero ("0.00 دولار"), like the US$0.00 it replaces.
    const amountOpts =
      String(currency).toUpperCase() === "USD" && !compact
        ? { minimumFractionDigits: 2, maximumFractionDigits: 2 }
        : opts;
    // Rendered-bidi verified in Chromium (live21a proof): an Arabic
    // abbreviation (ج.م) inside any isolate renders م left of ج, so
    // the token scans "450 م.ج" — reported live three rounds running.
    // The abbreviation is a symbol, not a word: LRO pins its glyphs
    // ج-then-م left-to-right beside the amount ("450 ج.م") in both
    // RTL and LTR containers, logical order untouched for copy/search.
    // A full word (دولار) keeps the plain RTL isolate.
    // NBSP: a plain space let the label wrap alone onto the next line.
    const amount = new Intl.NumberFormat("en-US", amountOpts).format(n);
    return label.includes(".")
      ? `\u2066${amount}\u00A0\u202D${label}\u202C\u2069`
      : `\u2067${amount}\u00A0${label}\u2069`;
  }
  try {
    const formatted = new Intl.NumberFormat(activeLocale, {
      style: "currency",
      currency,
      ...opts,
    }).format(n);
    return `\u2068${spaceCurrencyCode(formatted)}\u2069`;
  } catch {
    return `\u2068${currency} ${n.toLocaleString(activeLocale)}\u2069`;
  }
}

/**
 * A currency CODE (EGP, SAR) is not a symbol: some ICU builds render it glued to the
 * number ("EGP124,820") and others join it with a non-breaking space that disappears
 * in RTL flow. A code always gets exactly one plain space beside the number; a symbol
 * ($, £) is left exactly as Intl renders it. Pure so the spacing is testable.
 */
export function spaceCurrencyCode(formatted) {
  const leading = formatted.match(/^([A-Z]{3})[\s\u00A0]*(.+)$/);
  if (leading) return `${leading[1]} ${leading[2]}`;
  const trailing = formatted.match(/^(.+?)[\s\u00A0]*([A-Z]{3})$/);
  if (trailing) return `${trailing[1]} ${trailing[2]}`;
  return formatted;
}

export function formatNumber(n) {
  return new Intl.NumberFormat(activeLocale).format(n);
}

/**
 * A plain count (orders, customers, tokens) in Latin digits with grouping.
 * `n.toLocaleString()` with no locale follows the BROWSER: an Arabic browser
 * renders Arabic-Indic digits (٢٠٢٦), which inside the LTR shell's plaintext
 * text runs read reversed (٦٢٠٢) — UX pass Part 2, finding 14. The rest of
 * the app already pins Latin digits (ar-EG-u-nu-latn dates, cashier fmtInt);
 * counts follow the same rule here, in the one shared place.
 */
export function formatCount(n) {
  return new Intl.NumberFormat("en-US").format(Number(n) || 0);
}

/**
 * A percent as one bidi-isolated LTR token ("35%"): written bare inside
 * Arabic text, the % and digits reorder and read "%35". The isolate
 * (LRI…PDI) is the same treatment the pricing fix gave market prices.
 */
export function formatPercent(n) {
  return `\u2066${Number(n) || 0}%\u2069`;
}

// Dates follow the UI language, not the country profile: every country
// profile pins dateLocale to en-GB, so an Arabic UI got "6 Dec 2026".
// The provider keeps data-lang on <html>; without a document (tests,
// SSR) the module-level activeDateLocale — kept in sync by the provider
// via setDateLocale / setRegionalConfig — is the fallback.
function uiDateLocale() {
  const lang = uiLang();
  if (lang.startsWith("ar")) return "ar-EG-u-nu-latn";
  if (lang) return activeLocale;
  return activeDateLocale;
}

export function formatDate(d, opts) {
  return new Intl.DateTimeFormat(uiDateLocale(), opts || { day: "numeric", month: "short", year: "numeric" }).format(new Date(d));
}

const RegionalContext = createContext(null);

export function RegionalProvider({ children }) {
  const [countryCode, setCountryCode] = useState(() => {
    if (typeof window === "undefined") return DEFAULT_COUNTRY_CODE;
    return localStorage.getItem(STORAGE_KEY) || DEFAULT_COUNTRY_CODE;
  });
  // No provider around (a test, a portalled screen) means English dates: the
  // app itself always provides the language, so this only guards the fallback.
  const lang = useOptionalLang("en");

  const country = COUNTRIES[countryCode] || COUNTRIES[DEFAULT_COUNTRY_CODE];

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, countryCode);
    setRegionalConfig({ currency: country.currency, dateLocale: country.dateLocale });
    setDateLocale(lang === "ar" ? "ar-u-nu-latn" : country.dateLocale);
  }, [countryCode, country, lang]);

  const value = useMemo(
    () => ({ countryCode, setCountryCode, country, countries: COUNTRIES }),
    [countryCode, country]
  );
  return <RegionalContext.Provider value={value}>{children}</RegionalContext.Provider>;
}

export function useRegional() {
  const ctx = useContext(RegionalContext);
  if (!ctx) throw new Error("useRegional must be used within RegionalProvider");
  return ctx;
}
