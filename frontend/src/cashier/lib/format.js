// Shared number / date formatting for the whole system (Arabic labels).

import { currencyLabel } from "./receiptShop";

// The Egyptian pound until the signed-in shop says otherwise. A shop trades in ONE currency (the
// server's ``Tenant.currency``), so one module-level sign serves every amount on every screen
// without threading a prop through each of them.
const DEFAULT_CURRENCY = "ج.م";
let CURRENCY_CODE = "";
let signCache = { key: "", sign: DEFAULT_CURRENCY };

/** Set the currency every amount is written in, from the shop's ISO code.
 *  No currency / an unreadable code goes back to the pound (the old
 *  sign-based behaviour the currency tests pin). */
export function setShopCurrency(code) {
  CURRENCY_CODE = currencyLabel(code) ? String(code).trim().toUpperCase() : "";
}

/** The sign amounts are written with right now, in the UI language (round 3:
 *  English mode read the Arabic sign because the sign was frozen at sign-in). Cached per
 *  code+language so table rows do not rebuild an Intl formatter each. */
function uiLang() {
  let lang = typeof document !== "undefined"
    ? document.documentElement?.getAttribute?.("data-lang") || ""
    : "";
  if (!lang) {
    try { lang = localStorage.getItem("salesos.lang") || ""; } catch { /* storage unavailable */ }
  }
  return lang;
}

export function currencySign() {
  const lang = uiLang();
  const key = `${CURRENCY_CODE}|${lang}`;
  if (signCache.key !== key) {
    signCache = { key, sign: currencyLabel(CURRENCY_CODE, lang || undefined) || (lang === "en" ? "EGP" : DEFAULT_CURRENCY) };
  }
  return signCache.sign;
}

// A figure that rounds to nothing must read as nothing: -0.004 at two places is "0.00", not "-0.00"
// (JavaScript keeps the sign of a negative that rounds to zero, and so does a literal -0).
function groupedNumber(n, digits) {
  const text = n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return /^-[0.,]*$/.test(text) ? text.slice(1) : text;
}

/** Dialog direction follows the UI language: English mode must not stay RTL. */
export function uiDir() {
  return uiLang() === "en" ? "ltr" : "rtl";
}

// Arabic abbreviation sign (ج.م): LRO pins glyphs ج-then-م beside the
// amount — any isolate alone renders م left of ج ("450 م.ج", live,
// Chromium-verified). Full Arabic word: RTL isolate. Latin code: LTR.
function moneyToken(amount) {
  const sign = currencySign();
  if (/[\u0600-\u06FF]/.test(sign) && sign.includes(".")) {
    return `\u2066${amount}\u00A0\u202D${sign}\u202C\u2069`;
  }
  const isolate = /[\u0600-\u06FF]/.test(sign) ? "\u2067" : "\u2066";
  return `${isolate}${amount}\u00A0${sign}\u2069`;
}

export function fmtMoney(value) {
  const n = Number(value) || 0;
  return moneyToken(groupedNumber(n, 2));
}

/** An amount taken out of the drawer (returns, a deduction): a minus sign only when it is not nothing.
 * A return of -0.004 rounds to 0.00, and a bare `−${fmtMoney(...)}` wrote "−0.00" for it. */
export function fmtMoneyDeduction(value) {
  const body = fmtMoney(Math.abs(Number(value) || 0));
  // Minus inside the same isolate, before the amount logically.
  return /^[\u2066\u2067]0\.00[\s\u00A0]/.test(body) ? body : `${body[0]}−${body.slice(1)}`;
}

/** A figure that may be unknown (null/undefined): "—" instead of a zero that looks like a real amount. */
export function fmtMoneyOrDash(value) {
  return value === null || value === undefined ? "—" : fmtMoney(value);
}

/** Whole-pounds money for stat cards: still money, so it still carries the
 *  currency sign (deep-audit D-27: "485,000" with no sign read as a count). */
export function fmtMoneyShort(value) {
  const n = Number(value) || 0;
  return moneyToken(groupedNumber(n, 0));
}

export function fmtNumber(value, digits = 2) {
  const n = Number(value) || 0;
  return groupedNumber(n, digits);
}

/** Arabic number agreement for a counted noun: 0 and 1 and 2 have their own
 *  phrases, 3-10 take the plural, 11+ the singular accusative — «0موردًا»
 *  (UX pass part 2, finding 15) was both the wrong form and, in RTL flow, a
 *  space that collapsed. forms: { zero, one, two, few, many } where few/many
 *  are the noun alone and the number is written before it with a real space. */
export function arabicCount(n, forms) {
  const count = Number(n) || 0;
  if (count < 0) return `${fmtInt(count)} ${forms.many}`;
  if (count === 0) return forms.zero;
  if (count === 1) return forms.one;
  if (count === 2) return forms.two;
  if (count >= 3 && count <= 10) return `${fmtInt(count)} ${forms.few}`;
  return `${fmtInt(count)} ${forms.many}`;
}

export function fmtInt(value) {
  const n = Number(value) || 0;
  const text = n.toLocaleString("en-US");
  return text === "-0" ? "0" : text;
}

// Shop time is Cairo time (period.js SHOP_TZ), never the viewer's browser
// zone: an invoice issued 20:00 in the shop read 18:00 UTC on a UTC device.
// A naive timestamp from the server is UTC, so say so instead of letting
// Date() read it as browser-local.
const SHOP_TZ = "Africa/Cairo";
function parseInstant(iso) {
  const text = String(iso);
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/.test(text) ? text : `${text}Z`);
}

export function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = parseInstant(iso);
  const date = d.toLocaleDateString("ar-EG-u-nu-latn", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: SHOP_TZ });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: SHOP_TZ });
  return `\u2068${date} - ${time}\u2069`;
}

export function fmtDate(iso) {
  if (!iso) return "—";
  const d = parseInstant(iso);
  return `\u2068${d.toLocaleDateString("ar-EG-u-nu-latn", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: SHOP_TZ })}\u2069`;
}

/** The calendar day (YYYY-MM-DD) of an instant in the viewer's local time, for the date filters. */
export function localDay(iso) {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function fmtTime(iso) {
  if (!iso) return "—";
  return `\u2068${new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}\u2069`;
}

// Arabic labels for the shared status / type vocabularies.
export const INVOICE_STATUS = {
  paid: { label: "مسجّلة", tone: "success" }, // internal key kept; the POS records the sale, it never takes payment
  partial_return: { label: "مرتجع جزئي", tone: "warning" },
  returned: { label: "مرتجعة", tone: "danger" },
  suspended: { label: "معلقة", tone: "neutral" },
  cancelled: { label: "ملغاة", tone: "danger" },
};

export const PAYMENT_METHODS = {
  cash: { label: "نقدي", tone: "success" },
  card: { label: "بطاقة", tone: "info" },
  wallet: { label: "محفظة إلكترونية", tone: "violet" },
  credit: { label: "آجل", tone: "warning" },
  bank_transfer: { label: "تحويل بنكي", tone: "info" },
  mixed: { label: "مقسّم", tone: "violet" },
};

export const INVENTORY_STATUS = {
  in: { label: "متوفر", tone: "success" },
  low: { label: "منخفض", tone: "warning" },
  out: { label: "نافد", tone: "danger" },
};

export const PRODUCT_STATUS = {
  active: { label: "نشط", tone: "success" },
  inactive: { label: "متوقف", tone: "neutral" },
};

export const MOVEMENT_TYPES = {
  purchase: { label: "توريد", tone: "info" },
  sale: { label: "بيع", tone: "success" },
  return: { label: "مرتجع عميل", tone: "danger" },
  adjustment: { label: "تسوية جرد", tone: "warning" },
  supplier_return: { label: "مرتجع لمورد", tone: "danger" },
  supplier_return_reversal: { label: "إلغاء مرتجع مورد", tone: "info" },
  transfer_in: { label: "تحويل وارد", tone: "neutral" },
  transfer_out: { label: "تحويل صادر", tone: "neutral" },
  damage: { label: "تالف", tone: "danger" },
};

export const RETURN_STATUS = {
  completed: { label: "مكتمل", tone: "success" },
  review: { label: "قيد المراجعة", tone: "warning" },
};

export const EXCHANGE_STATUS = {
  completed: { label: "مكتمل", tone: "success" },
  review: { label: "قيد المراجعة", tone: "warning" },
};

export const REFUND_METHODS = {
  cash: { label: "نقدي", tone: "success" },
  card: { label: "بطاقة", tone: "info" },
  wallet: { label: "محفظة إلكترونية", tone: "violet" },
  balance: { label: "رصيد للعميل", tone: "primary" },
};

export const SETTLEMENT_TYPES = {
  collected: { label: "تحصيل فرق", tone: "violet" },
  refunded: { label: "رد فرق", tone: "danger" },
  even: { label: "بدون فرق", tone: "neutral" },
};

export const SUPPLIER_STATUS = {
  active: { label: "نشط", tone: "success" },
  inactive: { label: "متوقف", tone: "neutral" },
};

export const SUPPLIER_RETURN_SETTLEMENTS = {
  cash: { label: "استرداد نقدي", tone: "success" },
  credit: { label: "خصم من الحساب", tone: "info" },
  replace: { label: "استبدال بضاعة", tone: "violet" },
};

export const SHIFT_STATUS = {
  open: { label: "مفتوحة", tone: "success" },
  closed: { label: "مغلقة", tone: "neutral" },
};

export const ACTIVITY_TYPES = {
  sale: { label: "فاتورة بيع", tone: "success" },
  void: { label: "إلغاء فاتورة", tone: "warning" },
  return: { label: "مرتجع عميل", tone: "danger" },
  exchange: { label: "استبدال", tone: "primary" },
  purchase: { label: "توريد", tone: "info" },
  supplier_return: { label: "مرتجع مورد", tone: "primary" },
  supplier_payment: { label: "دفعة مورد", tone: "violet" },
  expense: { label: "مصروف", tone: "warning" },
  inventory: { label: "حركة مخزون", tone: "neutral" },
  shift: { label: "وردية", tone: "info" },
  discount: { label: "خصم", tone: "warning" },
  price_change: { label: "تغيير سعر", tone: "warning" },
  cash_movement: { label: "حركة درج", tone: "violet" },
  customer_account: { label: "حساب عميل", tone: "info" },
  stock_adjustment: { label: "تسوية مخزون", tone: "danger" },
  settings_change: { label: "تغيير إعدادات", tone: "warning" },
  permission_change: { label: "تغيير صلاحيات", tone: "danger" },
  login: { label: "دخول / خروج", tone: "neutral" },
};

export const BACKUP_STATUS = {
  completed: { label: "مكتملة", tone: "success" },
  running: { label: "قيد الإنشاء", tone: "info" },
  failed: { label: "فاشلة", tone: "danger" },
};

export const BACKUP_TYPES = {
  manual: { label: "يدوي", tone: "primary" },
  auto: { label: "تلقائي", tone: "violet" },
};