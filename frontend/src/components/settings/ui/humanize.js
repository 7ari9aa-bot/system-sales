/**
 * Display humanisation for raw server values inside settings pages.
 *
 * The server speaks in codes (`business.vertical = "apparel"`, an invoice
 * `status = "past_due"`, a usage `feature = "ai_agents"`). Rendering the code
 * verbatim in an otherwise Arabic screen is the UX-pass finding N8. The proper fix
 * for the common values is i18n keys — but this round may not touch ar.js/en.js
 * (the UX round owns them), so these pure helpers render the code as a readable
 * label instead: snake_case → Title Case, known acronyms kept upper-case, booleans
 * as Yes/No. When the keys land, callers switch to t() and delete the call site.
 */

/** Words that stay upper-case when a code is humanised. */
const ACRONYMS = new Set([
  "ai",
  "api",
  "pos",
  "sms",
  "vat",
  "eta",
  "url",
  "id",
  "sku",
  "csv",
  "qr",
  "ean",
  "upc",
  "pin",
  "2fa",
  "mfa",
  "sla",
  "crm",
  "egp",
  "sar",
]);

/**
 * Turn a raw code into a readable label: "ai_agents" → "AI Agents",
 * "past_due" → "Past Due", "apparel" → "Apparel", true → "Yes"/"نعم".
 * Numbers pass through; null/undefined/"" render as an em dash.
 */
export function humanizeValue(value, isAr = false) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? (isAr ? "نعم" : "Yes") : (isAr ? "لا" : "No");
  if (typeof value === "number") return String(value);
  const s = String(value);
  if (s === "true") return isAr ? "نعم" : "Yes";
  if (s === "false") return isAr ? "لا" : "No";
  return s
    .split(/[_-]+/)
    .filter(Boolean)
    .map((word) => {
      const lower = word.toLowerCase();
      if (ACRONYMS.has(lower)) return lower.toUpperCase();
      return word.charAt(0).toUpperCase() + word.slice(1);
    })
    .join(" ");
}

/**
 * Money with grouping and a space before the currency: "1200.00 EGP" →
 * "1,200.00 EGP". The missing space ("EGP124,820") and the missing grouping
 * are the same display bug: the number and its currency were concatenated
 * without formatting. Latin digits, en-GB grouping — the regional module's own
 * rule ("Latin digits for stable layout in both languages").
 */
export function formatMoney(value, currency, lang = "en") {
  const n = Number(value);
  if (lang === "ar" && currency && Number.isFinite(n)) {
    // Arabic currency name (ج.م. / ر.س.), Latin digits for stable layout,
    // bidi-isolated so the amount never renders reversed inside RTL text.
    try {
      const formatted = new Intl.NumberFormat("ar-EG-u-nu-latn", {
        style: "currency",
        currency,
        minimumFractionDigits: n % 1 === 0 ? 0 : 2,
        maximumFractionDigits: 2,
      }).format(n);
      return `\u2066${formatted}\u2069`;
    } catch {
      /* unknown currency code: fall through to the plain form */
    }
  }
  const decimals = String(value ?? "").includes(".") ? 2 : 0;
  const grouped = Number.isFinite(n)
    ? n.toLocaleString("en-GB", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      })
    : String(value ?? "");
  return currency ? `${grouped} ${currency}`.trim() : grouped;
}

/**
 * A full day in the UI language: "6 Dec 2026" in an Arabic screen is the
 * market locale (regional.js pins dateLocale en-GB for EG/SA) leaking into the
 * UI. Settings pages render dates in the language the person reads the screen
 * in; the regional module itself is shared and deliberately untouched here.
 */
export function formatDay(iso, lang = "en") {
  if (!iso) return "—";
  const locale = lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  try {
    const formatted = new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: lang === "ar" ? "long" : "short",
      year: "numeric",
    }).format(new Date(iso));
    // Bidi-isolate: an Arabic date inside RTL text rendered visually
    // reversed («2026 ديسمبر 19») without it.
    return lang === "ar" ? `\u2066${formatted}\u2069` : formatted;
  } catch {
    return String(iso);
  }
}
