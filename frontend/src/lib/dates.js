import { useCallback } from "react";
import { useI18n } from "@/lib/i18n";

const LOCALES = { en: "en-US", ar: "ar-EG-u-nu-latn" };

// Locale-aware relative time ("2m ago") and short day ("Sep 28") formatters.
export function useFormatters() {
  const { lang } = useI18n();
  const loc = LOCALES[lang] || LOCALES.en;

  const ago = useCallback(
    (iso) => {
      if (!iso) return "—";
      const diff = (new Date(iso).getTime() - Date.now()) / 1000;
      const rtf = new Intl.RelativeTimeFormat(loc, { numeric: "auto", style: "short" });
      const abs = Math.abs(diff);
      if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
      if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
      return rtf.format(Math.round(diff / 86400), "day");
    },
    [loc]
  );

  const day = useCallback(
    (iso) => (iso ? new Intl.DateTimeFormat(loc, { month: "short", day: "numeric" }).format(new Date(iso)) : "—"),
    [loc]
  );

  return { ago, day };
}
// ONE inbox time formatter (B-19): list rows and bubbles share the locale
// and numeral system (Latin digits in both languages, like the rest of the
// app), and a list row older than today says أمس / weekday / date instead
// of a bare clock time that reads as today.
export function formatBubbleTime(iso, lang = "ar") {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatListTime(iso, lang = "ar", now = new Date()) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const loc = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  const startOf = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86400000);
  if (days <= 0) return formatBubbleTime(iso, lang);
  if (days === 1) return lang === "ar" ? "أمس" : "Yesterday";
  if (days < 7) return date.toLocaleDateString(loc, { weekday: "long" });
  return date.toLocaleDateString(loc, { day: "2-digit", month: "2-digit", year: "numeric" });
}
