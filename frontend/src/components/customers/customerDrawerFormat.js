// Pure labels/formatting for the customer profile, extracted from
// CustomerDrawer.jsx (maintainer MNT-01, staged split). Note: these
// status/channel wordings intentionally differ in places from
// lib/ordersAction labels (profile history vs orders queue) and cover
// statuses the queue never shows (created/paid/fulfilled/draft);
// unifying the wording is a copy decision, not a refactor.

// Order statuses arrive from the API as English machine words ("confirmed"); the
// record page must show the merchant's language, never the raw word. Unknown
// future statuses fall back to the raw word rather than a blank badge.
const ORDER_STATUS_LABELS = {
  created: { ar: "جديد", en: "Created" },
  pending: { ar: "قيد الانتظار", en: "Pending" },
  confirmed: { ar: "مؤكّد", en: "Confirmed" },
  processing: { ar: "قيد التجهيز", en: "Processing" },
  paid: { ar: "مدفوع", en: "Paid" },
  stock_reserved: { ar: "محجوز المخزون", en: "Stock reserved" },
  fulfilled: { ar: "مُنفَّذ", en: "Fulfilled" },
  completed: { ar: "مكتمل", en: "Completed" },
  shipped: { ar: "تم الشحن", en: "Shipped" },
  delivered: { ar: "تم التوصيل", en: "Delivered" },
  cancelled: { ar: "ملغى", en: "Cancelled" },
  returned: { ar: "مُرجَع", en: "Returned" },
  draft: { ar: "مسودة", en: "Draft" },
};

const CHANNEL_LABELS = {
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  instagram: { ar: "إنستجرام", en: "Instagram" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  telegram: { ar: "تيليجرام", en: "Telegram" },
  webchat: { ar: "ويب شات", en: "Web Chat" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
};

export function channelLabel(channel, isAr) {
  const entry = CHANNEL_LABELS[channel];
  return entry ? (isAr ? entry.ar : entry.en) : channel;
}

export function orderStatusLabel(status, lang) {
  const entry = ORDER_STATUS_LABELS[status];
  if (!entry) return status;
  return lang === "ar" ? entry.ar : entry.en;
}

export function formatDate(value, lang = "ar") {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

