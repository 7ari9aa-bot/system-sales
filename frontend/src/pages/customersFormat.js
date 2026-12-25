// Pure formatting/labels for the customers page, extracted from
// Customers.jsx (maintainer MNT-01, staged split): no state, no fetching.

export const IMPORT_REASONS = {
  missing_name: { ar: "الاسم مفقود", en: "Missing name" },
  invalid_contact: { ar: "رقم هاتف أو بريد غير صحيح", en: "Invalid phone or email" },
  duplicate: { ar: "مكرر — مسجل لعميل آخر", en: "Duplicate — already registered" },
};

export function formatArabicDate(value, isAr) {
  if (!value) return "—";
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en-US", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Africa/Cairo",
  });
}

export const fmtCount = (value) => Number(value || 0).toLocaleString("en-US");


// Whole-book summary as the page's metric shape (null until it lands).
export function customerMetrics(summary) {
  if (!summary) return null;
  return {
    total: summary.total,
    active: summary.active,
    blocked: summary.blocked,
    totalLtv: Math.round(Number(summary.total_lifetime_value) || 0),
    avgLtv: Math.round(Number(summary.average_lifetime_value) || 0),
    vips: summary.vip,
  };
}

// Channel names as the customers list words them (the profile drawer's
// webchat wording differs on purpose — see customerDrawerFormat.js).
export function customerChannelLabels(isAr) {
  return {
    whatsapp: isAr ? "واتساب" : "WhatsApp",
    instagram: isAr ? "إنستجرام" : "Instagram",
    messenger: isAr ? "ماسنجر" : "Messenger",
    telegram: isAr ? "تيليجرام" : "Telegram",
    webchat: isAr ? "شات الموقع" : "Web chat",
    facebook: isAr ? "فيسبوك" : "Facebook",
  };
}
