/**
 * Pure model helpers for the Brand Marketing clean chat (slice C).
 *
 * No canned intents, no templates, no regex routing of merchant text live
 * here: free text is sent to the server as-is and the brain (or its honest
 * absence) decides what happens. These helpers only normalize wire shapes,
 * group recents, and turn structured context into a human label — raw
 * kind/id pairs never reach the merchant's screen.
 */

import { bm, bmLocale } from "../i18n";

export const MAX_MESSAGE_LENGTH = 4000;

const KIND_AR = {
  spec: "منشور",
  post: "منشور",
  campaign: "حملة",
  product: "منتج",
  week_plan: "خطة أسبوع",
  plan: "خطة أسبوع",
  plan_item: "عنصر في خطة الأسبوع",
  asset: "عنصر من المكتبة",
  account: "حساب",
  channel: "قناة",
};

const STATUS_AR = {
  draft: "مسودة",
  in_review: "بانتظار مراجعتك",
  changes_requested: "مطلوب تعديل",
  approved: "معتمد",
  rejected: "مرفوض",
  scheduled: "مجدول",
  published: "نُشر",
  verified: "نُشر وتُحقق منه",
  cancelled: "أُلغي",
  blocked: "متوقف لسبب",
  planned: "مخطط",
  running: "قيد التشغيل",
  done: "اكتملت",
  stopped: "توقفت",
  connected: "مرتبط",
  not_connected: "غير مرتبط",
  in_stock: "متاح",
  low_stock: "كمية قليلة",
  out_of_stock: "نافد",
  active: "يعمل",
  paused: "متوقف مؤقتًا",
  inactive: "غير مفعّل",
  ambiguous: "النتيجة غير مؤكدة",
  gate_pending: "يُفحص قبل النشر",
  publishing: "يُنشر الآن",
  failed: "فشل",
  expired: "انتهت مدته",
  superseded: "نسخة قديمة",
};

const STATUS_EN = {
  draft: "Draft", in_review: "Awaiting your review", changes_requested: "Changes requested",
  approved: "Approved", rejected: "Rejected", scheduled: "Scheduled", published: "Published",
  verified: "Published and verified", cancelled: "Cancelled", blocked: "Blocked",
  planned: "Planned", running: "Running", done: "Completed", stopped: "Stopped",
  connected: "Connected", not_connected: "Not connected", in_stock: "In stock",
  low_stock: "Low stock", out_of_stock: "Out of stock", active: "On", paused: "Paused",
  inactive: "Not activated", ambiguous: "Outcome uncertain", gate_pending: "Checked before publishing",
  publishing: "Publishing now", failed: "Failed", expired: "Expired", superseded: "Old version",
};
export const statusAr = (value, lang = "ar") =>
  (lang === "en" ? STATUS_EN[value] : STATUS_AR[value]) || null;

const CHANNEL_AR = {
  facebook: "فيسبوك",
  instagram: "إنستجرام",
  messenger: "ماسنجر",
  whatsapp: "واتساب",
  tiktok: "تيك توك",
  web: "الموقع",
};

const CHANNEL_EN = {
  facebook: "Facebook", instagram: "Instagram", messenger: "Messenger",
  whatsapp: "WhatsApp", tiktok: "TikTok", web: "Website",
};
export const channelAr = (value, lang = "ar") =>
  (lang === "en" ? CHANNEL_EN[value] : CHANNEL_AR[value]) || null;

const KIND_EN = {
  spec: "Post", post: "Post", campaign: "Campaign", product: "Product",
  week_plan: "Week plan", plan: "Week plan", plan_item: "Week plan item",
  asset: "Library item", account: "Account", channel: "Channel",
};

/** Arabic-only error surface: never echo raw English detail to the merchant. */
export function errorAr(error, fallback, lang = "ar") {
  const fb = fallback ?? bm(lang, "لم تكتمل العملية، حاول مرة أخرى.", "The action did not complete, try again.");
  if (error?.status === 404 || error?.status === 501)
    return bm(lang, "تسويق البراند غير مفعّل بعد في هذه البيئة.", "Brand marketing is not activated in this environment yet.");
  if (error?.status === 403)
    return bm(lang, "تسويق البراند غير متاح لحسابك الحالي — ربما غير مشمول في خطتك أو لا تسمح به صلاحيتك.", "Brand marketing is not available to your current account — it may not be in your plan, or your permission does not allow it.");
  if (error?.status === 409)
    return bm(lang, "الجدولة تحتاج تفعيلًا كاملًا، الوضع الحالي تجهيز ومراجعة فقط.", "Scheduling needs full activation; the current mode is preparation and review only.");
  const message = error?.message || "";
  // Envelope message is Arabic when the backend wrote one; anything
  // Latin-heavy is a raw detail we refuse to show the merchant. In
  // English UI the Arabic server sentence is not echoed either — the
  // localized fallback is the honest frontend-owned copy.
  if (lang !== "en" && message && /[؀-ۿ]/.test(message)) return message;
  return fb;
}

/** True when the threads surface itself is absent (flag off, or the
 * backend threads slice has not landed yet). The UI must say so honestly
 * instead of inventing recents or a fake single-session history. */
export function isThreadsUnavailable(error) {
  return error?.status === 404 || error?.status === 501;
}

export function newIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function")
    return crypto.randomUUID();
  return `bm-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

function asArray(payload) {
  if (Array.isArray(payload)) return payload;
  if (Array.isArray(payload?.items)) return payload.items;
  if (Array.isArray(payload?.threads)) return payload.threads;
  if (Array.isArray(payload?.messages)) return payload.messages;
  return [];
}

export function normalizeThread(raw) {
  if (!raw || raw.id == null) return null;
  return {
    id: String(raw.id),
    title: (raw.title || "").trim() || null,
    status: raw.status === "archived" || raw.archived ? "archived" : "active",
    created_at: raw.created_at || null,
    updated_at: raw.updated_at || raw.last_message_at || raw.created_at || null,
    last_message_preview: raw.last_message_preview || raw.preview || null,
  };
}

export function normalizeThreads(payload) {
  return asArray(payload)
    .map(normalizeThread)
    .filter(Boolean)
    .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
}

/** Server status -> UI status. A failed turn stays failed (with its
 * retry affordance) instead of being repainted as sent; completed is
 * the only server state that reads as delivered. */
export function normalizeStatus(rawStatus) {
  if (rawStatus === "failed") return "failed";
  if (rawStatus === "pending") return "pending";
  return "sent";
}

export function normalizeMessage(raw, fallbackId = null) {
  if (!raw) return null;
  const role = raw.role === "merchant" || raw.role === "user" ? "merchant" : "assistant";
  return {
    id: raw.id != null ? String(raw.id) : fallbackId,
    role,
    body: raw.body ?? raw.content ?? raw.text ?? "",
    cards: Array.isArray(raw.cards) ? raw.cards : [],
    created_at: raw.created_at || null,
    sequence_no: raw.sequence_no ?? null,
    provenance: raw.provenance || null,
    status: normalizeStatus(raw.status),
    server_status: raw.status || null,
    idempotency_key: raw.idempotency_key || null,
  };
}

export function normalizeMessages(payload) {
  return asArray(payload).map((m) => normalizeMessage(m)).filter((m) => m && m.id);
}

/** Merge server rows into what is on screen without duplicates: an
 * optimistic merchant bubble is replaced by its server row (matched by
 * idempotency key), everything else dedupes by id. Order is preserved. */
export function mergeMessages(current, incoming) {
  const next = [...current];
  for (const message of incoming) {
    if (!message) continue;
    const byKey = message.idempotency_key
      ? next.findIndex((m) => m.idempotency_key === message.idempotency_key)
      : -1;
    if (byKey >= 0) {
      next[byKey] = { ...message, status: normalizeStatus(message.status) };
      continue;
    }
    const byId = next.findIndex((m) => m.id === message.id);
    if (byId >= 0)
      next[byId] = { ...next[byId], ...message, status: normalizeStatus(message.status) };
    else next.push(message);
  }
  return next;
}

/** Recents grouping for the sidebar list: اليوم / أمس / أقدم من ذلك.
 * `now` is injectable so tests are deterministic. */
export function groupRecents(threads, now = new Date(), lang = "ar") {
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = startOfDay(now);
  const yesterday = today - 24 * 60 * 60 * 1000;
  const groups = [
    { id: "today", label: bm(lang, "اليوم", "Today"), threads: [] },
    { id: "yesterday", label: bm(lang, "أمس", "Yesterday"), threads: [] },
    { id: "older", label: bm(lang, "قبل ذلك", "Earlier"), threads: [] },
  ];
  for (const thread of threads) {
    const at = thread.updated_at ? new Date(thread.updated_at).getTime() : NaN;
    if (!Number.isNaN(at) && at >= today) groups[0].threads.push(thread);
    else if (!Number.isNaN(at) && at >= yesterday) groups[1].threads.push(thread);
    else groups[2].threads.push(thread);
  }
  return groups.filter((g) => g.threads.length > 0);
}

export function threadTitle(thread, lang = "ar") {
  if (thread?.title) return thread.title;
  if (thread?.last_message_preview) return thread.last_message_preview;
  return bm(lang, "محادثة بدون عنوان", "Untitled conversation");
}

/**
 * Human label for the structured context chip. The merchant sees what the
 * conversation is about («المنشور: تشكيلة الشتا») — never a raw kind or id.
 * The label is display-only; only {kind, id, revision, spec_hash} is sent.
 */
export function contextLabel(context, lang = "ar") {
  if (!context) return null;
  const kindLabel =
    (lang === "en" ? KIND_EN[context.kind] : KIND_AR[context.kind]) ||
    bm(lang, "عنصر محدد", "Selected item");
  const name = (context.label || context.headline || context.title || "").trim();
  return name ? `${kindLabel}: ${name}` : kindLabel;
}

/** The structured selection as it goes on the wire (no display label). */
export function contextSelection(context) {
  if (!context?.kind || context?.id == null) return null;
  return {
    kind: context.kind,
    id: String(context.id),
    revision: context.revision ?? null,
    spec_hash: context.spec_hash ?? null,
  };
}

/** Brain-off is a server fact (provenance), never guessed from copy. */
export function isBrainOffMessage(message) {
  return message?.provenance?.reason === "brain_not_configured";
}

/** System notices are labelled by provenance so a canned state line is
 * never presented as model speech. Null = a real model reply. */
const NOTICE_AR = {
  brain_not_configured: "تنبيه من النظام — عقل التسويق غير مفعّل بعد، سُجّل طلبك فقط",
  element_ambiguous: "تنبيه من النظام — يلزم تحديد العنصر أولًا",
  structured_intent: "نتيجة إجراء من النظام — ليست ردًا من عقل التسويق",
  brain_error: "تنبيه من النظام — لم يكتمل هذا الرد",
};
const NOTICE_EN = {
  brain_not_configured: "System notice — the marketing brain is not activated yet; your request was only recorded",
  element_ambiguous: "System notice — the item must be identified first",
  structured_intent: "Result of a system action — not a reply from the marketing brain",
  brain_error: "System notice — this reply did not complete",
};
export function systemNoticeLabel(message, lang = "ar") {
  if (!message || message.role === "merchant") return null;
  return (lang === "en" ? NOTICE_EN : NOTICE_AR)[message.provenance?.reason] || null;
}

export function formatTime(value, lang = "ar") {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(bmLocale(lang), { hour: "numeric", minute: "2-digit" });
}

export function formatDayTime(value, lang = "ar") {
  if (!value) return bm(lang, "غير محدد", "Not set");
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return bm(lang, "غير محدد", "Not set");
  return date.toLocaleString(bmLocale(lang), {
    weekday: "long",
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
  });
}
