/**
 * Settings search index — the shell-level entries + the matching rules.
 *
 * Research (second pass §4.5): search must understand plain words — Arabic + English +
 * dialect + common misspellings, hamza/alef-insensitive, no exact-match requirement —
 * and each result must show the setting, a one-line "what this does" and its breadcrumb,
 * and jump STRAIGHT to the control, not to a category page.
 *
 * Entry shape (EXACT — siblings must match it):
 *   { id, label, helper, synonyms: [strings], route, controlId, breadcrumb }
 *
 * `controlId` is the DOM id of the control on the target page; a null controlId means
 * the result deep-links to a screen that is not a settings page (sizes/colours live on
 * the product screen). `breadcrumb` is the path shown under the result.
 *
 * Fragment entries (shop/staff pages + channels pages) are imported above and spread
 * into settingsSearchEntries below; withFragmentBreadcrumb fills their default
 * breadcrumb per route. The search functions below already accept any entries array,
 * so they need no change.
 */

/**
 * The no-results support link. There is NO FIHRIST support WhatsApp number anywhere —
 * not in the repo, not on fihrist.world, not via web search; support is email-only
 * (support@fihrist.world). Do NOT invent a wa.me number here: until HAMED supplies a
 * real support WhatsApp number, the link goes to the real support channel and the
 * label says so honestly. Swapping in a WhatsApp URL later is this one constant.
 */
import { shopStaffSearchEntries } from "@/pages/settings/redesign/searchEntries.shopStaff";
import { channelsSearchEntries } from "@/pages/settings/redesign/searchEntries.channels";

export const SETTINGS_SEARCH_SUPPORT = {
  label: "تواصل مع الدعم",
  labelKey: "rd.search.support",
  href: "mailto:support@fihrist.world",
};

/** Normalize Arabic + Latin for matching: hamza/alef-insensitive, teh-marbuta-insensitive. */
export function normalizeArabic(text) {
  if (text == null) return "";
  return String(text)
    .toLowerCase()
    .replace(/[أإآٱ]/g, "ا")
    .replace(/ى/g, "ي")
    .replace(/ة/g, "ه")
    .replace(/ؤ/g, "و")
    .replace(/ئ/g, "ي")
    // Arabic-Indic digits (١٢٣) are how many owners type numbers.
    .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(/[\u064B-\u0652\u0670]/g, "")
    .replace(/\u0640/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Words an owner wraps around the thing they want ("عايز أغيّر الباسورد",
 * "how do I change the tax") — they carry no destination, so they must not
 * veto the match. Only the meaningful tokens have to land somewhere.
 */
const QUERY_STOPWORDS = new Set([
  "عايز", "عاوز", "عايزه", "اريد", "أريد", "ابغي", "أبغى", "ازاي", "إزاي",
  "كيف", "فين", "وين", "اغير", "أغير", "تغيير", "اعمل", "أعمل", "اضبط",
  "ال", "في", "من", "علي", "على", "الى", "إلى", "عن", "هو", "هي", "انا",
  "أنا", "لي", "عندي", "بتاعي", "بتاع", "ده", "دي", "كده", "ممكن", "لو",
  "سمحت", "فضلك", "how", "do", "i", "to", "the", "a", "an", "change",
  "set", "where", "is", "my", "can", "please", "want",
]);

function queryTokens(query) {
  const tokens = normalizeArabic(query).split(" ").filter(Boolean);
  const meaningful = tokens.filter((token) => !QUERY_STOPWORDS.has(token));
  // A query of ONLY stopwords ("تغيير" alone) still searches as typed.
  return meaningful.length ? meaningful : tokens;
}

/** One-edit typo tolerance for longer words: ضريبة→ضريبه already collapses,
 * but فاتورة typed فاتورا / خصم typed خسم should still land. Short words
 * stay exact — one edit on 2–3 letters matches half the index. */
function withinOneEdit(a, b) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  let j = 0;
  let edits = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { i += 1; j += 1; continue; }
    edits += 1;
    if (edits > 1) return false;
    if (a.length > b.length) i += 1;
    else if (b.length > a.length) j += 1;
    else { i += 1; j += 1; }
  }
  return edits + (a.length - i) + (b.length - j) <= 1;
}

function fuzzyWordMatch(token, text) {
  if (token.length < 4) return false;
  return text.split(" ").some((word) => word.length >= 4 && withinOneEdit(token, word));
}

function entryText(entry) {
  return normalizeArabic(
    [entry.label, entry.helper, ...(entry.synonyms || [])].filter(Boolean).join(" "),
  );
}

function labelText(entry) {
  return normalizeArabic(entry.label);
}

function synonymText(entry) {
  return normalizeArabic((entry.synonyms || []).join(" "));
}

/**
 * Ranked search over an entries array. Every query token must match somewhere in the
 * entry (label/synonyms/helper); label hits outrank synonym hits, which outrank helper
 * hits. Returns the matching entries, best first, without mutating them.
 */
export function searchSettingsEntries(entries, query, { limit = 8 } = {}) {
  const tokens = queryTokens(query);
  if (tokens.length === 0 || !Array.isArray(entries)) return [];
  const scored = [];
  const fullQuery = normalizeArabic(query);
  for (const entry of entries) {
    const label = labelText(entry);
    const synonyms = synonymText(entry);
    const text = entryText(entry);
    let score = 0;
    // A whole-phrase synonym («تغيير الخطة») is a deliberate alias for
    // one page; token scoring alone loses it because «تغيير» is a
    // stopword and «الخطة» alone matches the billing page first.
    if ((entry.synonyms || []).some((syn) => normalizeArabic(syn) === fullQuery)) score += 20;
    let matched = true;
    for (const token of tokens) {
      // An exact synonym («كاشير» for staff) is a deliberate alias and
      // outranks a label that merely contains the word («الباركود
      // وأجهزة الكاشير»).
      if ((entry.synonyms || []).some((syn) => normalizeArabic(syn) === token)) score += 12;
      else if (label.includes(token)) score += 10;
      else if (synonyms.includes(token)) score += 6;
      else if (text.includes(token)) score += 3;
      else if (fuzzyWordMatch(token, text)) score += 2;
      else {
        matched = false;
        break;
      }
    }
    if (matched) scored.push({ entry, score });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored.slice(0, limit).map(({ entry }) => entry);
}

/**
 * The no-results fallback: the `count` closest entries, never empty while the index
 * is non-empty. Ranks by partial overlap (a query token that appears inside an entry
 * word, or vice versa); entries with no overlap at all fall back to index
 * order, so the panel always offers somewhere to go.
 */
export function closestSettingsEntries(entries, query, count = 3) {
  if (!Array.isArray(entries) || entries.length === 0) return [];
  const tokens = queryTokens(query);
  const wordsOf = (entry) => entryText(entry).split(" ").filter(Boolean);
  const scored = entries.map((entry, index) => {
    const words = wordsOf(entry);
    let score = 0;
    for (const token of tokens) {
      for (const word of words) {
        // Substring overlap, not just prefix: "ضريبه" must find "الضريبه".
        if (word.includes(token) || token.includes(word)) score += 1;
      }
    }
    return { entry, score, index };
  });
  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.slice(0, count).map(({ entry }) => entry);
}

/**
 * Shell-level entries: the 6 items, account, the 4 Advanced items, and the sizes
 * pointer (sizes/colours are product data, not a setting — the result says so and
 * deep-links to the product screen, per research §4.5).
 */
/** Default breadcrumb per route for fragment entries (they carry none). */
const FRAGMENT_BREADCRUMBS = {
  "/settings/shop": "الإعدادات / المحل والفروع",
  "/settings/shop/hours": "الإعدادات / المحل والفروع / ساعات العمل",
  "/settings/shop/branches": "الإعدادات / المحل والفروع / الفروع",
  "/settings/shop/branches/:branchId": "الإعدادات / المحل والفروع / الفرع",
  "/settings/shop/inventory": "الإعدادات / المحل والفروع / المخزون والطلبات",
  "/settings/shop/purchasing": "الإعدادات / المحل والفروع / المشتريات",
  "/settings/shop/catalog": "الإعدادات / المحل والفروع / المنتجات",
  "/settings/shop/policies": "الإعدادات / المحل والفروع / سياسات المحل",
  "/settings/shop/approvals": "الإعدادات / المحل والفروع / طلبات الاعتماد",
  "/settings/shop/history": "الإعدادات / المحل والفروع / سجل النشاط",
  "/settings/shop/advanced": "الإعدادات / المحل والفروع / جميع مفاتيح الإعدادات",
  "/settings/staff": "الإعدادات / الموظفون والكاشير",
  "/settings/receipt": "الإعدادات / الفاتورة والضريبة",
  "/settings/returns": "الإعدادات / المرتجعات والخصومات",
  "/settings/channels": "الإعدادات / القنوات والرسائل",
  "/settings/channels/messenger-profile": "الإعدادات / القنوات والرسائل",
  "/settings/channels/whatsapp-templates": "الإعدادات / القنوات والرسائل",
  "/settings/channels/manual-connect": "الإعدادات / القنوات والرسائل",
  "/settings/notifications": "الإعدادات / التنبيهات",
  "/settings/notifications/events": "الإعدادات / التنبيهات",
  "/settings/notifications/delivery": "الإعدادات / التنبيهات",
  "/settings/notifications/sounds": "الإعدادات / التنبيهات",
  "/settings/notifications/quiet-hours": "الإعدادات / التنبيهات",
  "/settings/notifications/test": "الإعدادات / التنبيهات",
  "/settings/account": "الإعدادات / حسابي",
  "/settings/account/closure": "الإعدادات / حسابي / إغلاق الحساب",
  "/settings/security": "الإعدادات / الأمان",
  "/settings/security/password": "الإعدادات / الأمان",
  "/settings/security/two-factor": "الإعدادات / الأمان",
  "/settings/security/screen-lock": "الإعدادات / الأمان",
  "/settings/security/devices": "الإعدادات / الأمان",
  "/settings/security/email": "الإعدادات / الأمان",
  "/settings/security/policies": "الإعدادات / الأمان",
  "/settings/security/privacy": "الإعدادات / الأمان",
  "/settings/advanced/billing": "الإعدادات / الخطة والفوترة",
  "/settings/advanced/einvoice": "الإعدادات / متقدمة / الفاتورة الإلكترونية",
  "/settings/advanced/barcode": "الإعدادات / متقدمة / الباركود والأجهزة",
  "/settings/staff/pin": "الإعدادات / الموظفون والكاشير / الرقم السري",
  "/settings/staff/permissions": "الإعدادات / الموظفون والكاشير / صلاحيات الكاشير",
  "/settings/staff/shift-cash": "الإعدادات / الموظفون والكاشير / إغلاق الوردية والنقدية",
  "/settings/staff/policy": "الإعدادات / الموظفون والكاشير / سياسة الفريق",
  "/settings/receipt/tax": "الإعدادات / الفاتورة والضريبة / الضريبة",
  "/settings/receipt/payments": "الإعدادات / الفاتورة والضريبة / طرق الدفع",
  "/settings/returns/discounts": "الإعدادات / المرتجعات والخصومات / الخصومات",
  "/settings/returns/pricing": "الإعدادات / المرتجعات والخصومات / سياسة الأسعار",
  "/settings/returns/deposit": "الإعدادات / المرتجعات والخصومات / العربون",
  "/settings/advanced/einvoice/identity": "الإعدادات / متقدمة / الفاتورة الإلكترونية / بيانات المنشأة",
  "/settings/advanced/einvoice/defaults": "الإعدادات / متقدمة / الفاتورة الإلكترونية / الإعدادات الافتراضية",
  "/settings/advanced/einvoice/receipts": "الإعدادات / متقدمة / الفاتورة الإلكترونية / قائمة الإيصالات",
  "/settings/advanced/barcode/devices": "الإعدادات / متقدمة / الباركود والأجهزة / أجهزة الكاشير",
  "/settings/advanced/billing/invoices": "الإعدادات / الخطة والفوترة / فواتير الاشتراك",
  "/settings/plans/request": "الإعدادات / الخطط / طلب تغيير الخطة",
  "/settings/advanced/billing/renewal": "الإعدادات / الخطة والفوترة / سياسات التجديد",
  
};

/** Fill a fragment entry's missing breadcrumb from its route. */
function withFragmentBreadcrumb(entry) {
  if (entry.breadcrumb) return entry;
  return { ...entry, breadcrumb: FRAGMENT_BREADCRUMBS[entry.route] || "الإعدادات" };
}

const RAW_SETTINGS_SEARCH_ENTRIES = [
  {
    id: "shop",
    label: "المحل والفروع",
    helper: "اسم المحل ورقم الهاتف والعنوان والعملة",
    synonyms: ["محل", "shop", "store", "عنوان", "اسم المحل", "بيانات المحل"],
    route: "/settings/shop",
    controlId: "shop-name",
    breadcrumb: "الإعدادات / المحل والفروع",
  },
  {
    id: "staff",
    label: "الموظفون والكاشير",
    helper: "الموظفون وأدوارهم ودعواتهم",
    synonyms: ["كاشير", "موظف", "موظفون", "staff", "cashier", "employee"],
    route: "/settings/staff",
    controlId: "staff-list",
    breadcrumb: "الإعدادات / الموظفون والكاشير",
  },
  {
    id: "receipt",
    label: "الفاتورة والضريبة",
    helper: "ماذا يظهر في الفاتورة، ومعاينتها قبل الطباعة",
    synonyms: ["فاتورة", "فاتوره", "إيصال", "ايصال", "وصل", "receipt", "bill", "invoice"],
    route: "/settings/receipt",
    controlId: "receipt-header",
    breadcrumb: "الإعدادات / الفاتورة والضريبة",
  },
  {
    id: "returns",
    label: "المرتجعات والخصومات",
    helper: "مهلة المرتجع، والاسترداد أو الاستبدال، وأسباب المرتجع",
    synonyms: ["مرتجع", "إرجاع", "ارجاع", "استرجاع", "تبديل", "return", "refund"],
    route: "/settings/returns",
    controlId: "return-days",
    breadcrumb: "الإعدادات / المرتجعات والخصومات",
  },
  {
    id: "channels",
    label: "القنوات والرسائل",
    helper: "واتساب وماسنجر وإنستجرام: الربط والرسائل التلقائية",
    synonyms: ["واتساب", "ماسنجر", "إنستغرام", "انستجرام", "WhatsApp", "whatsapp", "Instagram", "instagram", "Messenger", "messenger", "رسائل", "قنوات", "channels"],
    route: "/settings/channels",
    controlId: "rd-channel-whatsapp",
    breadcrumb: "الإعدادات / القنوات والرسائل",
  },
  {
    id: "notifications",
    label: "التنبيهات",
    helper: "متى نرسل لك تنبيهاً: طلب جديد، مقاس يقترب من النفاد، ملخص اليوم",
    synonyms: ["تنبيه", "إشعار", "اشعار", "notification", "notifications", "رسالة تنبيه", "ملخص"],
    route: "/settings/notifications",
    controlId: "rd-notif-functions",
    breadcrumb: "الإعدادات / التنبيهات",
  },
  {
    id: "account",
    label: "حسابي",
    helper: "اسمك ورقم هاتفك ولغة التطبيق",
    synonyms: ["حسابي", "حساب", "ملفي", "profile", "لغتي", "لغة"],
    route: "/settings/account",
    controlId: "rd-account-name",
    breadcrumb: "الإعدادات / حسابي",
  },
  {
    id: "security",
    label: "الأمان",
    helper: "كلمة المرور والتحقق بخطوتين والأجهزة المسجلة",
    synonyms: ["أمان", "security", "كلمة المرور", "password", "تحقق بخطوتين", "2fa", "أجهزة", "قفل الشاشة"],
    route: "/settings/security",
    controlId: "rd-security-functions",
    breadcrumb: "الإعدادات / الأمان",
  },
  {
    id: "advanced-billing",
    label: "الخطة والفوترة",
    helper: "خطتك الحالية وتاريخ تجديدها",
    synonyms: ["خطة", "باقة", "فوترة", "فاتورة الاشتراك", "billing", "plan", "اشتراك", "تجديد"],
    route: "/settings/advanced/billing",
    controlId: "rd-billing-plan",
    breadcrumb: "الإعدادات / الخطة والفوترة",
  },
  {
    id: "advanced-einvoice",
    label: "الفاتورة الإلكترونية",
    helper: "ربط الفاتورة الإلكترونية بمصلحة الضرائب",
    synonyms: ["فاتورة إلكترونية", "فاتوره الكترونيه", "ZATCA", "zatca", "هيئة الزكاة", "e-invoice", "einvoice"],
    route: "/settings/advanced/einvoice",
    controlId: "rd-einvoice-connect",
    breadcrumb: "الإعدادات / متقدمة / الفاتورة الإلكترونية",
  },
  {
    id: "advanced-barcode",
    label: "الباركود والأجهزة",
    helper: "صيغة الباركود وتوليده التلقائي",
    synonyms: ["باركود", "barcode"],
    route: "/settings/advanced/barcode",
    controlId: "rd-barcode-auto_generate",
    breadcrumb: "الإعدادات / متقدمة / الباركود والأجهزة",
  },
  {
    id: "advanced-activity",
    label: "سجل النشاط",
    helper: "من فعل ماذا ومتى: المرتجعات وتغيير الأسعار",
    synonyms: ["نشاط", "سجل", "activity", "log", "من فعل"],
    route: "/settings/shop/history",
    controlId: "shop-history",
    breadcrumb: "الإعدادات / المحل والفروع / سجل النشاط",
  },
  {
    id: "agents",
    label: "الوكيل",
    helper: "مساعد المتجر ووكيل الرد ووظائف الوكيلين",
    synonyms: ["مساعد", "وكيل", "وكلاء", "ذكاء اصطناعي", "agent", "agents", "صوت المساعد"],
    route: "/settings/agents",
    controlId: null,
    breadcrumb: "الإعدادات / الوكيل",
  },
  {
    id: "agent-dialect",
    label: "لهجة الوكيل",
    helper: "اللهجة التي يرد بها الوكيل على العملاء",
    synonyms: ["لهجة", "dialect", "مصري", "سعودي", "خليجي"],
    route: "/settings/agents/language",
    controlId: "agent-dialect",
    breadcrumb: "الإعدادات / الوكيل / اللهجة",
  },
  {
    id: "agent-console",
    label: "تشغيل الوكيل والموافقات",
    helper: "تشغيل الوكيلين وإيقافهما، والموافقات المنتظرة لقرارك، واستهلاكهما",
    synonyms: ["موافقات", "اعتماد", "تشغيل الوكيل", "إيقاف الوكيل", "استهلاك", "approvals", "usage"],
    route: "/settings/agents/console",
    controlId: "agent-console",
    breadcrumb: "الإعدادات / الوكيل / التشغيل والموافقات",
  },
  {
    id: "agent-knowledge",
    label: "معرفة الوكيل",
    helper: "معلومات إضافية يعرفها الوكيل عن متجرك",
    synonyms: ["معرفة", "knowledge", "معلومات الوكيل"],
    route: "/settings/agents/knowledge",
    controlId: "agent-knowledge",
    breadcrumb: "الإعدادات / الوكيل / المعرفة",
  },
  {
    id: "plans",
    label: "الخطط",
    helper: "خطط الاشتراك وأسعارها والقنوات المتاحة في كل خطة",
    synonyms: ["خطط", "الخطط", "باقات", "plans", "pricing plans", "أسعار الخطط"],
    route: "/settings/plans",
    controlId: "plans-grid",
    breadcrumb: "الإعدادات / الخطط",
  },
  {
    id: "plans-compare",
    label: "مقارنة الخطط",
    helper: "القنوات والحدود في كل خطة، في جدول واحد",
    synonyms: ["مقارنة الخطط", "compare plans", "مقارنة الباقات", "حدود الخطط"],
    route: "/settings/plans/compare",
    controlId: "plans-matrix",
    breadcrumb: "الإعدادات / الخطط / مقارنة الخطط",
  },
  {
    id: "agent-assistant",
    label: "مساعد المتجر",
    helper: "هوية مساعد المتجر وشخصيته وصوته وذاكرته وسلوكه وقنواته وحدود تكلفته",
    synonyms: ["مساعد المتجر", "store assistant", "مساعدك", "هوية المساعد", "صوت المساعد"],
    route: "/settings/agents/assistant",
    controlId: "agent-group-assistant",
    breadcrumb: "الإعدادات / الوكيل / مساعد المتجر",
  },
  {
    id: "agent-reply",
    label: "وكيل الرد",
    helper: "هوية وكيل الرد على العملاء وشخصيته وصوته وذاكرته وسلوكه وقنواته وحدود تكلفته",
    synonyms: ["وكيل الرد", "reply agent", "الرد على العملاء", "وكيل العملاء"],
    route: "/settings/agents/reply",
    controlId: "agent-group-reply",
    breadcrumb: "الإعدادات / الوكيل / وكيل الرد",
  },
  {
    id: "agent-recording",
    label: "تسجيل المكالمات",
    helper: "تسجيل المكالمات ومدة الاحتفاظ بنصوصها",
    synonyms: ["تسجيل المكالمات", "تسجيل", "recording", "call recording", "الاحتفاظ بالتسجيلات"],
    route: "/settings/agents/recording",
    controlId: "agent-recording",
    breadcrumb: "الإعدادات / الوكيل / تسجيل المكالمات",
  },
  {
    id: "agent-advanced",
    label: "إعدادات الوكيل المتقدمة",
    helper: "إعدادات إضافية للوكيلين",
    synonyms: ["إعدادات الوكيل المتقدمة", "agent advanced", "متقدم الوكيل"],
    route: "/settings/agents/advanced",
    controlId: "agent-advanced",
    breadcrumb: "الإعدادات / الوكيل / إعدادات متقدمة",
  },
  {
    id: "sizes",
    label: "المقاسات والألوان",
    helper: "تُضاف المقاسات والألوان من صفحة المنتج نفسها — اضغط لفتح إضافة منتج",
    synonyms: ["مقاس", "مقاسات", "جدول المقاسات", "دليل المقاسات", "لون", "ألوان", "size", "sizes", "colour", "color", "colors"],
    route: "/cashier/products/new",
    controlId: null,
    breadcrumb: "المنتجات / إضافة منتج",
  },
  {
    id: "all-settings",
    label: "جميع مفاتيح الإعدادات",
    helper: "كل مفاتيح إعدادات النظام بنطاقها",
    synonyms: ["كل الإعدادات", "مفاتيح الإعدادات", "all settings"],
    route: "/settings/shop/advanced",
    controlId: "shop-advanced",
    breadcrumb: "الإعدادات / المحل والفروع / جميع مفاتيح الإعدادات",
  },
  {
    id: "shop-approvals",
    label: "طلبات الاعتماد",
    helper: "تغييرات حساسة لا تُنفَّذ إلا بعد اعتماد المالك",
    synonyms: ["طلبات الاعتماد", "اعتماد", "موافقة", "طلب تغيير", "approvals", "change requests"],
    route: "/settings/shop/approvals",
    controlId: "shop-approvals",
    breadcrumb: "الإعدادات / المحل والفروع / طلبات الاعتماد",
  },
  {
    id: "security-policies",
    label: "سياسات أمان المحل",
    helper: "كلمات مرور قوية وعناوين IP المسموح بها ومدة الاحتفاظ بالسجلات",
    synonyms: ["أمان", "ip", "عناوين مسموحة", "كلمات مرور قوية", "security"],
    route: "/settings/security/policies",
    controlId: "rd-security-policies",
    breadcrumb: "الإعدادات / الأمان / سياسات أمان المحل",
  },
  {
    id: "customer-privacy",
    label: "خصوصية العملاء",
    helper: "طلبات حذف بيانات العملاء وتصديرها",
    synonyms: ["خصوصية العملاء", "خصوصية", "حذف بيانات عميل", "privacy", "customer privacy"],
    route: "/settings/security/privacy",
    controlId: "rd-customer-privacy",
    breadcrumb: "الإعدادات / الأمان",
  },
  // Fragments wired at integration: shop/staff pages (W2) + channels pages (W3).
  ...shopStaffSearchEntries.map(withFragmentBreadcrumb),
  ...channelsSearchEntries.map(withFragmentBreadcrumb),
];

/**
 * i18n (live-review round 2): every entry carries dictionary keys for its
 * displayed label/helper/breadcrumb (rd.search.*); the Arabic text stays as
 * the fallback and as search fodder, synonyms stay bilingual on purpose
 * (they are matching terms, never displayed). SettingsSearch resolves the
 * keys with t() so English mode searches and reads in English.
 */
const BREADCRUMB_KEYS = {
  "الإعدادات / المحل والفروع": "rd.search.crumb.shop",
  "الإعدادات / المحل والفروع / ساعات العمل": "rd.search.crumb.shopHours",
  "الإعدادات / المحل والفروع / الفروع": "rd.search.crumb.shopBranches",
  "الإعدادات / المحل والفروع / الفرع": "rd.search.crumb.branch",
  "الإعدادات / المحل والفروع / المخزون والطلبات": "rd.search.crumb.shopInventory",
  "الإعدادات / المحل والفروع / المشتريات": "rd.search.crumb.shopPurchasing",
  "الإعدادات / المحل والفروع / المنتجات": "rd.search.crumb.shopCatalog",
  "الإعدادات / المحل والفروع / سياسات المحل": "rd.search.crumb.shopPolicies",
  "الإعدادات / المحل والفروع / طلبات الاعتماد": "rd.search.crumb.shopApprovals",
  "الإعدادات / المحل والفروع / سجل النشاط": "rd.search.crumb.shopHistory",
  "الإعدادات / المحل والفروع / جميع مفاتيح الإعدادات": "rd.search.crumb.shopAdvanced",
  "الإعدادات / الموظفون والكاشير": "rd.search.crumb.staff",
  "الإعدادات / الفاتورة والضريبة": "rd.search.crumb.receipt",
  "الإعدادات / المرتجعات والخصومات": "rd.search.crumb.returns",
  "الإعدادات / القنوات والرسائل": "rd.search.crumb.channels",
  "الإعدادات / التنبيهات": "rd.search.crumb.notifications",
  "الإعدادات / حسابي": "rd.search.crumb.account",
  "الإعدادات / حسابي / إغلاق الحساب": "rd.search.crumb.accountClosure",
  "الإعدادات / الأمان": "rd.search.crumb.security",
  "الإعدادات / الأمان / سياسات أمان المحل": "rd.search.crumb.securityPolicies",
  "الإعدادات / الخطة والفوترة": "rd.search.crumb.billing",
  "الإعدادات / متقدمة / الفاتورة الإلكترونية": "rd.search.crumb.einvoice",
  "الإعدادات / متقدمة / الباركود والأجهزة": "rd.search.crumb.barcode",
  "الإعدادات / متقدمة / سجل النشاط": "rd.search.crumb.activity",
  "الإعدادات / الوكيل": "rd.search.crumb.agents",
  "الإعدادات / الوكيل / اللهجة": "rd.search.crumb.agentDialect",
  "الإعدادات / الوكيل / التشغيل والموافقات": "rd.search.crumb.agentConsole",
  "الإعدادات / الوكيل / المعرفة": "rd.search.crumb.agentKnowledge",
  "المنتجات / إضافة منتج": "rd.search.crumb.sizes",
  "الإعدادات / متقدمة / كل الإعدادات": "rd.search.crumb.all",
  "الإعدادات / الأمان / سياسات أمان المحل": "rd.search.crumb.securityPolicies",
  "الإعدادات / الأمان": "rd.search.crumb.security",
  "الإعدادات / الخطة والفوترة / السنة المالية": "rd.search.crumb.fiscalYear",
  "الإعدادات / الموظفون والكاشير / الرقم السري": "rd.search.crumb.staffPin",
  "الإعدادات / الموظفون والكاشير / صلاحيات الكاشير": "rd.search.crumb.staffPermissions",
  "الإعدادات / الموظفون والكاشير / إغلاق الوردية والنقدية": "rd.search.crumb.staffShiftCash",
  "الإعدادات / الموظفون والكاشير / سياسة الفريق": "rd.search.crumb.staffPolicy",
  "الإعدادات / الفاتورة والضريبة / الضريبة": "rd.search.crumb.receiptTax",
  "الإعدادات / الفاتورة والضريبة / طرق الدفع": "rd.search.crumb.receiptPayments",
  "الإعدادات / المرتجعات والخصومات / الخصومات": "rd.search.crumb.returnsDiscounts",
  "الإعدادات / المرتجعات والخصومات / سياسة الأسعار": "rd.search.crumb.returnsPricing",
  "الإعدادات / المرتجعات والخصومات / العربون": "rd.search.crumb.returnsDeposit",
  "الإعدادات / متقدمة / الفاتورة الإلكترونية / بيانات المنشأة": "rd.search.crumb.einvoiceIdentity",
  "الإعدادات / متقدمة / الفاتورة الإلكترونية / الإعدادات الافتراضية": "rd.search.crumb.einvoiceDefaults",
  "الإعدادات / متقدمة / الفاتورة الإلكترونية / قائمة الإيصالات": "rd.search.crumb.einvoiceReceipts",
  "الإعدادات / متقدمة / الباركود والأجهزة / أجهزة الكاشير": "rd.search.crumb.barcodeDevices",
  "الإعدادات / الخطة والفوترة / فواتير الاشتراك": "rd.search.crumb.billingInvoices",
  "الإعدادات / الخطط / طلب تغيير الخطة": "rd.search.crumb.plansRequest",
  "الإعدادات / الخطط": "rd.search.crumb.plans",
  "الإعدادات / الخطط / مقارنة الخطط": "rd.search.crumb.plansCompare",
  "الإعدادات / الوكيل / مساعد المتجر": "rd.search.crumb.agentAssistant",
  "الإعدادات / الوكيل / وكيل الرد": "rd.search.crumb.agentReply",
  "الإعدادات / الوكيل / تسجيل المكالمات": "rd.search.crumb.agentRecording",
  "الإعدادات / الوكيل / إعدادات متقدمة": "rd.search.crumb.agentAdvanced",
  "الإعدادات / الخطة والفوترة / سياسات التجديد": "rd.search.crumb.billingRenewal",
  "الإعدادات": "rd.search.crumb.settings"
};

export const settingsSearchEntries = RAW_SETTINGS_SEARCH_ENTRIES.map((entry) => ({
  ...entry,
  labelKey: `rd.search.${entry.id}.label`,
  helperKey: `rd.search.${entry.id}.helper`,
  breadcrumbKey: BREADCRUMB_KEYS[entry.breadcrumb],
}));
