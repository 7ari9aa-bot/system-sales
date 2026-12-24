/**
 * Homepage formatting helpers. Money arrives as decimal strings; exact
 * values are grouped from the string itself (never through float64) and
 * sums of the given totals use integer cents, so a drawer figure cannot
 * drift from the card figure beside it.
 */

export function num(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

/** Decimal string -> integer cents (BigInt), rounding half away from zero. */
export function moneyCents(value) {
  const text = String(value ?? "0").trim();
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(text);
  if (!match) return BigInt(Math.round(num(value) * 100));
  const [, sign, whole, frac = ""] = match;
  let cents = BigInt(whole) * 100n + BigInt((frac + "00").slice(0, 2) || "0");
  if (frac.length > 2 && frac[2] >= "5") cents += 1n;
  return sign === "-" ? -cents : cents;
}

export function centsToMoney(cents) {
  const negative = cents < 0n;
  const abs = negative ? -cents : cents;
  const whole = abs / 100n;
  const frac = String(abs % 100n).padStart(2, "0");
  return `${negative ? "-" : ""}${whole}.${frac}`;
}

/** Sum decimal-string amounts exactly, returning a decimal string. */
export function addMoney(values) {
  return centsToMoney(values.reduce((sum, v) => sum + moneyCents(v), 0n));
}

const AR_CURRENCY = { EGP: "ج.م", SAR: "ر.س", AED: "د.إ", KWD: "د.ك", USD: "دولار" };

export function currencyLabel(currency, lang) {
  const code = String(currency || "EGP").toUpperCase();
  return lang === "en" ? code : AR_CURRENCY[code] || code;
}

function groupInt(digits) {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/**
 * Exact grouped amount with currency, e.g. "1,284,951 ج.م" / "EGP 1,284,951".
 * Money is cents: sub-cent inputs (the assistant's per-token cost arrives
 * as e.g. "0.850784") round half away from zero to "0.85" instead of
 * printing raw precision no one can act on.
 */
export function exactMoney(value, lang, currency) {
  const [whole, frac = ""] = centsToMoney(moneyCents(value)).split(".");
  const sign = whole.startsWith("-") ? "-" : "";
  const trimmed = frac.replace(/0+$/, "");
  const amount = `${sign}${groupInt(whole.replace("-", ""))}${trimmed ? `.${trimmed.padEnd(2, "0")}` : ""}`;
  const label = currencyLabel(currency, lang);
  if (lang === "en") return `\u2066${label}\u00A0${amount}\u2069`;
  // Same rendered-bidi rule as lib/regional formatCurrency: Arabic
  // visual order — ج is the abbreviation's rightmost glyph and the
  // amount sits right of it, so RTL scanning reads "450 ج.م" like the
  // cashier's labels. RLI + NBSP keeps that in both directions and
  // stops the label wrapping alone.
  return `\u2067${amount}\u00A0${label}\u2069`;
}

/** Arabic currency label as-is: inside the RTL unit span ("مليون ج.م")
 *  natural bidi already puts ج rightmost; an LRO pin reversed it. */
export function pinCurrencyLabel(label) {
  return label;
}

function trimDecimal(n, digits) {
  const fixed = n.toFixed(digits);
  return fixed.includes(".") ? fixed.replace(/\.?0+$/, "") : fixed;
}

/**
 * Abbreviated amount for card headlines: { value, unit } rendered as two
 * spans so the unit can sit in the secondary type role. The exact figure
 * always lives in the drawer.
 */
export function abbrevMoney(value, lang, currency) {
  const n = num(value);
  const abs = Math.abs(n);
  const label = currencyLabel(currency, lang);
  if (abs >= 1_000_000) {
    return {
      value: trimDecimal(n / 1_000_000, 2),
      unit: lang === "en" ? `M\u00A0${label}` : `مليون\u00A0${pinCurrencyLabel(label)}`,
    };
  }
  if (abs >= 10_000) {
    return {
      value: trimDecimal(n / 1000, 1),
      unit: lang === "en" ? `K\u00A0${label}` : `ألف\u00A0${pinCurrencyLabel(label)}`,
    };
  }
  const exact = exactMoney(value, lang, currency);
  const amount = exact.replace(/[\u2066\u2067\u2069\u202A-\u202E]/g, "").replace(`\u00A0${label}`, "").replace(`${label}\u00A0`, "");
  return { value: amount, unit: lang === "en" ? label : pinCurrencyLabel(label) };
}

/** Abbreviated plain number (chart axis / peak labels), no currency. */
export function abbrevNumber(value, lang) {
  const n = num(value);
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${trimDecimal(n / 1_000_000, 2)} ${lang === "en" ? "M" : "مليون"}`;
  if (abs >= 10_000) return `${trimDecimal(n / 1000, 1)} ${lang === "en" ? "K" : "ألف"}`;
  return groupInt(String(Math.round(n)));
}

export function formatCount(value) {
  return new Intl.NumberFormat("en-US").format(Math.round(num(value)));
}

function localeFor(lang) {
  return lang === "en" ? "en-GB" : "ar-EG-u-nu-latn";
}

/** "الخميس 24 ديسمبر 2026" in the shop timezone. */
export function formatBusinessDate(asOf, lang, timeZone) {
  const date = new Date(asOf);
  if (Number.isNaN(date.getTime())) return "";
  try {
    return new Intl.DateTimeFormat(localeFor(lang), {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
      timeZone: timeZone || undefined,
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(localeFor(lang), {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    }).format(date);
  }
}

/** "17:20" in the shop timezone, Latin digits. */
export function formatTime(value, timeZone) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZone: timeZone || undefined,
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).format(date);
  }
}

/** Hour (0-23) of an instant in the shop timezone. */
export function hourInZone(value, timeZone) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  try {
    const parts = new Intl.DateTimeFormat("en-GB", {
      hour: "2-digit",
      hourCycle: "h23",
      timeZone: timeZone || undefined,
    }).formatToParts(date);
    const hour = Number(parts.find((p) => p.type === "hour")?.value);
    return Number.isFinite(hour) ? hour % 24 : null;
  } catch {
    return date.getHours();
  }
}

/** Date-only or datetime value -> "25 ديسمبر" (no timezone day shift). */
export function formatDay(value, lang, timeZone) {
  if (!value) return "";
  const text = String(value);
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  const date = dateOnly
    ? new Date(Date.UTC(Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3]), 12))
    : new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  return new Intl.DateTimeFormat(localeFor(lang), {
    day: "numeric",
    month: "long",
    timeZone: dateOnly ? "UTC" : timeZone || undefined,
  }).format(date);
}

/** The calendar day (YYYY-MM-DD) an expected value falls on, as written. */
export function dayKey(value) {
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(String(value || ""));
  return match ? match[1] : null;
}

/** Incoming is delayed when its expected day is before the business day. */
export function isDelayed(order, businessDate) {
  const expected = dayKey(order?.expected_at);
  if (!expected || !businessDate) return false;
  const status = String(order?.status || "").toLowerCase();
  if (["received", "completed", "cancelled", "canceled", "closed"].includes(status)) return false;
  return expected < businessDate;
}

/** "4 عصرًا" / "4 PM" style hour label. */
export function hourLabel(hour, lang) {
  const h = ((Math.round(num(hour)) % 24) + 24) % 24;
  if (lang === "en") {
    if (h === 0) return "12 AM";
    if (h === 12) return "12 PM";
    return h < 12 ? `${h} AM` : `${h - 12} PM`;
  }
  if (h === 0) return "12 منتصف الليل";
  if (h < 12) return `${h} صباحًا`;
  if (h === 12) return "12 ظهرًا";
  if (h < 18) return `${h - 12} عصرًا`;
  return `${h - 12} مساءً`;
}

export const CHANNEL_KEYS = {
  pos: "home.command.channel.pos",
  cashier: "home.command.channel.pos",
  store: "home.command.channel.pos",
  whatsapp: "home.command.channel.whatsapp",
  instagram: "home.command.channel.instagram",
  messenger: "home.command.channel.messenger",
  facebook: "home.command.channel.facebook",
  telegram: "home.command.channel.telegram",
  web: "home.command.channel.web",
  online: "home.command.channel.web",
  website: "home.command.channel.web",
  unknown: "home.command.channel.unknown",
};

export const KIND_KEYS = {
  sale: "home.command.kind.sale",
  refund: "home.command.kind.refund",
  return: "home.command.kind.refund",
  exchange: "home.command.kind.exchange",
  purchase: "home.command.kind.purchase",
  supplier_payment: "home.command.kind.supplierPayment",
  customer_payment: "home.command.kind.customerPayment",
  expense: "home.command.kind.expense",
  stock_in: "home.command.kind.stockIn",
  stock_out: "home.command.kind.stockOut",
  shift_open: "home.command.kind.shiftOpen",
  shift_close: "home.command.kind.shiftClose",
  order: "home.command.kind.order",
  receipt: "home.command.kind.purchase",
};
