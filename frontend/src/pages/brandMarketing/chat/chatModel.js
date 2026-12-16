/**
 * Pure model helpers for the Brand Marketing clean chat (slice C).
 *
 * No canned intents, no templates, no regex routing of merchant text live
 * here: free text is sent to the server as-is and the brain (or its honest
 * absence) decides what happens. These helpers only normalize wire shapes,
 * group recents, and turn structured context into a human label — raw
 * kind/id pairs never reach the merchant's screen.
 */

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
  in_review: "مستني مراجعتك",
  changes_requested: "مطلوب تعديل",
  approved: "معتمد",
  rejected: "مرفوض",
  scheduled: "متجدول",
  published: "اتنشر",
  verified: "اتنشر واتأكد",
  cancelled: "اتلغى",
  blocked: "متوقف لسبب",
  planned: "مخطط",
  running: "يعملة",
  done: "خلصت",
  stopped: "توقّف",
  connected: "مربوط",
  not_connected: "غير مربوط",
  in_stock: "متاح",
  low_stock: "كمية قليلة",
  out_of_stock: "نافد",
  active: "يعمل",
  paused: "متوقف مؤقتًا",
  inactive: "غير مفعَّل",
  ambiguous: "النتيجة غير مؤكدة",
  gate_pending: "يُفحص قبل النشر",
  publishing: "يُنشَر الآن",
  failed: "فشل",
  expired: "انتهت مدته",
  superseded: "نسخة قديمة",
};

export const statusAr = (value) => STATUS_AR[value] || null;

const CHANNEL_AR = {
  facebook: "فيسبوك",
  instagram: "إنستجرام",
  messenger: "ماسنجر",
  whatsapp: "واتساب",
  tiktok: "تيك توك",
  web: "الموقع",
};

export const channelAr = (value) => CHANNEL_AR[value] || null;

/** Arabic-only error surface: never echo raw English detail to the merchant. */
export function errorAr(error, fallback = "العملية لم تكتمل، حاول مرة أخرى.") {
  if (error?.status === 404 || error?.status === 501)
    return "تسويق البراند غير مفعَّل بعد في البيئة هذه.";
  if (error?.status === 403)
    return "تسويق البراند غير متاح لحسابك الحالي — ممكن يكون ليس ضمن خطتك أو صلاحيتك ما تسمحش بيه.";
  if (error?.status === 409)
    return "الجدولة تحتاج إلى تفعيل كامل، والوضع الحالي تجهيز ومراجعة فقط.";
  const message = error?.message || "";
  // Envelope message is Arabic when the backend wrote one; anything
  // Latin-heavy is a raw detail we refuse to show the merchant.
  if (message && /[؀-ۿ]/.test(message)) return message;
  return fallback;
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
export function groupRecents(threads, now = new Date()) {
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const today = startOfDay(now);
  const yesterday = today - 24 * 60 * 60 * 1000;
  const groups = [
    { id: "today", label: "اليوم", threads: [] },
    { id: "yesterday", label: "أمس", threads: [] },
    { id: "older", label: "أقدم من ذلك", threads: [] },
  ];
  for (const thread of threads) {
    const at = thread.updated_at ? new Date(thread.updated_at).getTime() : NaN;
    if (!Number.isNaN(at) && at >= today) groups[0].threads.push(thread);
    else if (!Number.isNaN(at) && at >= yesterday) groups[1].threads.push(thread);
    else groups[2].threads.push(thread);
  }
  return groups.filter((g) => g.threads.length > 0);
}

export function threadTitle(thread) {
  if (thread?.title) return thread.title;
  if (thread?.last_message_preview) return thread.last_message_preview;
  return "محادثة بدون عنوان";
}

/**
 * Human label for the structured context chip. The merchant sees what the
 * conversation is about («المنشور: تشكيلة الشتا») — never a raw kind or id.
 * The label is display-only; only {kind, id, revision, spec_hash} is sent.
 */
export function contextLabel(context) {
  if (!context) return null;
  const kindLabel = KIND_AR[context.kind] || "عنصر محدد";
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
  brain_not_configured: "تنبيه من النظام — عقل التسويق غير مفعَّل بعد، طلبك اتسجل بس",
  element_ambiguous: "تنبيه من النظام — تحتاج إلى تحديد العنصر أولًا",
  structured_intent: "نتيجة إجراء من النظام — ليست ردًا من عقل التسويق",
  brain_error: "تنبيه من النظام — لم يكتمل هذا الرد",
};
export function systemNoticeLabel(message) {
  if (!message || message.role === "merchant") return null;
  return NOTICE_AR[message.provenance?.reason] || null;
}

export function formatTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("ar-EG", { hour: "numeric", minute: "2-digit" });
}

export function formatDayTime(value) {
  if (!value) return "غير محدد";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "غير محدد";
  return date.toLocaleString("ar-EG", {
    weekday: "long",
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
  });
}
