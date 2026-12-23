import { useOptionalLang } from "@/lib/i18n";

/**
 * Brand Marketing copy, Arabic and English side by side.
 *
 * This surface was Arabic-only (hardcoded strings, dir="rtl") while the
 * rest of the dashboard follows the owner's language choice. Every
 * string here now carries both: `bm(lang, "تسويق البراند", "Brand
 * marketing")`. Inline pairs instead of dictionary keys because the
 * Arabic is the source copy this surface was written in — a reviewer
 * reads the exact sentence and its translation in one place, and the
 * pair can never drift from a key in another file.
 *
 * Without an I18nProvider around (unit tests, isolated renders) the
 * language is Arabic, which is what this surface always showed.
 * Server-written copy (assistant replies, decision-card titles, error
 * sentences the backend composed) keeps the server's language; this
 * only localizes what the frontend itself says.
 */
export function bm(lang, ar, en) {
  return lang === "en" ? en : ar;
}

export function useBmLang() {
  return useOptionalLang("ar");
}

/** Locale for dates/times on this surface, following the UI language. */
export function bmLocale(lang) {
  return lang === "en" ? "en-EG" : "ar-EG";
}
