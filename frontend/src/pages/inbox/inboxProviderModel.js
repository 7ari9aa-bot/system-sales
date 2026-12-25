import { previewLine } from "@/lib/inboxPreview";
import { formatBubbleTime, formatListTime } from "@/lib/dates";
import { customerInitials } from "@/lib/customerIdentity";
import { isDemoConversation } from "@/lib/inboxDemoData";

// Pure inbox model: constants, row/message mapping and merge rules,
// extracted from InboxProvider.jsx (maintainer MNT-01, staged split).
// The provider keeps state/effects/sending; everything here is a pure
// function of its arguments and unit-tested directly.

export const INBOX_PAGE_SIZE = 50;
export const MESSAGE_PAGE_SIZE = 50;
export const CHAT_LIST_MIN_WIDTH = 280;
export const CHAT_LIST_MAX_WIDTH = 560;
export const CHAT_PANE_MIN_WIDTH = 360;
export const CHAT_LIST_DEFAULT_WIDTH = 350;
export const CHAT_LIST_WIDTH_STORAGE_KEY = "fihrist:inboxChatListWidth";
// Per-user keys (B-33): a shared machine must not leak one member's layout/themes to the next.
export const userKey = (base, userId) => (userId ? `${base}:${userId}` : base);
export const MESSENGER_THEME_STORAGE_KEY = "fihrist:messengerChatThemes";
// Pastel discs live in whatsapp-theme.css (--wa-avatar-1..7); the model
// only picks one by hash, so no literal colour sits outside the token file.
const WHATSAPP_AVATAR_COLORS = ["var(--wa-avatar-1)", "var(--wa-avatar-2)", "var(--wa-avatar-3)", "var(--wa-avatar-4)", "var(--wa-avatar-5)", "var(--wa-avatar-6)", "var(--wa-avatar-7)"];

export function clampChatListWidth(value, max = CHAT_LIST_MAX_WIDTH) {
  return Math.min(max, Math.max(CHAT_LIST_MIN_WIDTH, Math.round(value)));
}

export function isDemoConversationRow(row) {
  return isDemoConversation(row?.id);
}

export function whatsappAvatarColor(value) {
  const key = String(value || "contact");
  let hash = 0;
  for (let index = 0; index < key.length; index += 1) hash = (hash * 31 + key.charCodeAt(index)) | 0;
  return WHATSAPP_AVATAR_COLORS[(hash >>> 0) % WHATSAPP_AVATAR_COLORS.length];
}

// B-19: one formatter for list + bubbles (lib/dates). List rows older than
// today say أمس/weekday/date; bubbles always show the clock time.
export function displayTime(value, lang = "ar") {
  return formatBubbleTime(value, lang);
}

// Localized fallback errors (B-20): a server message wins, otherwise the
// owner's language — never a hard-coded English sentence in an Arabic UI.
export function errText(error, lang, ar, en) {
  return error?.message || (lang === "ar" ? ar : en);
}

// Merge a fresh first page over what is loaded: fresh rows first (server
// order), older loaded pages kept after, loaded messages preserved so a
// poll never blanks the open thread or drops local echoes (B-06/B-24).
function sameRow(a, b) {
  // Shallow field equality (messages by reference): an unchanged row
  // keeps its object identity across ticks, so memoized rows/list items
  // skip re-rendering instead of the whole list repainting per frame.
  const keys = Object.keys(b);
  if (Object.keys(a).length !== keys.length) return false;
  return keys.every((key) => a[key] === b[key]);
}

export function mergeConversations(existing, fresh) {
  const byId = new Map((existing || []).map((row) => [row.id, row]));
  const merged = fresh.map((row) => {
    const old = byId.get(row.id);
    if (!old) return row;
    const candidate = old.messages?.length ? { ...row, messages: old.messages } : row;
    return sameRow(old, candidate) ? old : candidate;
  });
  const freshIds = new Set(fresh.map((row) => row.id));
  return [...merged, ...(existing || []).filter((row) => !freshIds.has(row.id))];
}

// Same opaque shape the server's encode_cursor makes ({created_at,id}
// base64url JSON): the delta read asks only for messages after the last
// one already on screen.
export function encodeAfterCursor(createdAt, id) {
  const payload = JSON.stringify({ created_at: createdAt, id });
  return btoa(payload).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

// --- Message delta/reconcile rules (perf majors 2026-12-25) ---
// The provider owns fetching/state; how a fetched page merges into the
// open thread is pure and lives here with the other merge rules.

// Last message the server confirmed (real uuid, not a local echo): the
// delta read asks only for what came after it.
export function lastServerMessage(messages) {
  return [...(messages || [])].reverse()
    .find((m) => m.createdAt && !m.unsaved && /^[0-9a-f-]{36}$/i.test(String(m.id))) || null;
}

export function deltaMessagesPath(conversationId, lastServer, pageSize) {
  const base = `/conversations/${conversationId}/messages?limit=${pageSize}`;
  return lastServer
    ? `${base}&after_cursor=${encodeAfterCursor(lastServer.createdAt, lastServer.id)}`
    : base;
}

// Apply a message-list update to one conversation row in the channel
// map. An update returning the same array keeps the row's identity, so
// a no-op delta does not re-render the thread.
export function mapConversationMessages(previous, channelId, conversationId, update) {
  return {
    ...previous,
    [channelId]: (previous[channelId] || []).map((row) => {
      if (row.id !== conversationId) return row;
      const messages = update(row.messages || []);
      return messages === row.messages ? row : { ...row, messages };
    }),
  };
}

// Delta append: only messages not already on screen; same array back
// when the delta brought nothing new.
export function appendDeltaMessages(existing, fresh) {
  const known = new Set((existing || []).map((m) => m.id));
  const added = (fresh || []).filter((m) => !known.has(m.id));
  return added.length ? [...(existing || []), ...added] : existing;
}

// Full-page reconcile: fresh rows win, but a locally-known reaction /
// quick-reply the server page has not caught up with survives, and
// local echoes newer than the page stay after it. The poll also keeps
// older loaded pages before the fresh window; the initial load does not.
export function reconcileFreshMessages(existing, fresh, { keepOlder = false } = {}) {
  // One id, one row — in every bucket. The old partition let an
  // unsaved echo older than the fresh window land in BOTH `older`
  // (createdAt before the window) and `echoes` (unsaved), and an
  // empty fresh page put every loaded message in both, so the thread
  // rendered duplicates. Buckets are now disjoint by construction:
  // echoes are claimed first, older excludes anything claimed, and
  // duplicate ids inside either input collapse to the first copy.
  const seen = new Set();
  const messages = (fresh || []).filter((m) => {
    if (seen.has(m.id)) return false;
    seen.add(m.id);
    return true;
  });
  const freshIds = new Set(messages.map((m) => m.id));
  const localById = new Map();
  for (const m of existing || []) {
    if (!localById.has(m.id)) localById.set(m.id, m);
  }
  const local = [...localById.values()];
  const merged = messages.map((m) => {
    const known = localById.get(m.id);
    if (!known) return m;
    return {
      ...m,
      ...(known.myReaction && !m.myReaction ? { myReaction: known.myReaction, reactions: known.reactions } : {}),
      ...(known.quickReplies?.length && !m.quickReplies?.length ? { quickReplies: known.quickReplies } : {}),
    };
  });
  const lastFreshAt = String(messages.at(-1)?.createdAt || "");
  const echoes = local.filter(
    (m) => !freshIds.has(m.id) && (m.unsaved || (messages.length > 0 && String(m.createdAt || "") > lastFreshAt)),
  );
  const echoIds = new Set(echoes.map((m) => m.id));
  const older = keepOlder
    ? local.filter(
      (m) => !freshIds.has(m.id) && !echoIds.has(m.id)
        && (!messages.length || String(m.createdAt || "") < String(messages[0].createdAt || "")),
    )
    : [];
  return [...older, ...merged, ...echoes];
}

// Older page prepend: drop anything already loaded, keep server order.
export function prependOlderMessages(existing, older) {
  const existingIds = new Set((existing || []).map((message) => message.id));
  return [...(older || []).filter((message) => !existingIds.has(message.id)), ...(existing || [])];
}

export function toMessage(message, lang = "ar") {
  return {
    id: message.id,
    side: message.direction === "outbound" ? "out" : "in",
    // A file sent without a caption has no text; `media_type` is a code ("audio"),
    // not something to show.
    text: message.body || "",
    fileName: message.filename || "",
    time: displayTime(message.created_at, lang),
    createdAt: message.created_at,
    status: message.status,
    // Why a send failed, when the server knows (provider refusal, closed
    // window, dead token). The bubble shows it with a Retry button.
    error: message.error || null,
    // The provider's numeric error code (131030, 190, ...) — the bubble maps
    // it to a sentence the owner can act on instead of printing raw JSON.
    errorCode: message.error_code ?? null,
    senderType: message.sender_type,
    ai: message.sender_type === "ai",
    // Where an outbound message was written: the phone's WhatsApp Business app, the app's own
    // imported history, or here. The bubble labels it (Business App / AI / FIHRIST).
    source: message.source || null,
    mediaUrl: message.media_url,
    mediaType: message.media_type,
    contentType: message.content_type || "text",
    card: message.card || null,
    edited: Boolean(message.edited),
    deleted: Boolean(message.deleted),
    replyTo: message.reply_to || null,
    reactions: Array.isArray(message.reactions) ? message.reactions : [],
    myReaction: message.my_reaction || "",
    quickReplies: Array.isArray(message.quick_replies) ? message.quick_replies : [],
    telegramSender: message.telegram_sender || "",
    telegramPoll: message.telegram_poll || null,
    interactive: message.interactive || null,
    order: message.order || null,
    call: message.call || null,
    structured: message.structured || null,  };
}

export function toConversation(row, channel, t, lang = "ar") {
  const status = String(row.status || "open").toLowerCase();
  const approvalStatus = status === "waiting_approval" || status === "approval";
  const viewStatus = approvalStatus
    ? "approval"
    : status === "waiting_ai"
      ? "ai"
      : status === "closed"
        ? "resolved"
        : "waiting";
  // Instagram names a customer only by a number until the profile is read: a real name wins,
  // then the @handle, and the bare number is the last resort.
  const bareNumber = /^\d{8,}$/.test(String(row.customer_name || "").trim());
  const handle = row.customer_handle ? `@${String(row.customer_handle).replace(/^@/, "")}` : "";
  const customer =
    (!bareNumber && row.customer_name) || handle || row.customer_name || row.customer_phone || row.customer_id || "—";
  return {
    id: row.id,
    customer,
    initials: customerInitials(customer),
    color: channel?.id === "whatsapp"
      ? whatsappAvatarColor(row.customer_id || customer)
      : channel?.accent || "hsl(var(--primary))",
    channel: row.channel,
    preview: previewLine(row, t),
    status: viewStatus,
    backendStatus: status,
    assigneeUserId: row.assignee_user_id || null,
    unread: Number(row.unread_count) || 0,
    time: formatListTime(row.last_message_at, lang),
    customerId: row.customer_id || null,
    lastAt: row.last_message_at || null,
    lastCustomerMessageAt: row.last_customer_message_at || null,
    phone: row.customer_phone || "",
    handle,
    needsProfile: row.channel === "instagram" && (bareNumber || !row.customer_avatar_url),
    lastDirection: row.last_message_direction || null,
    slaStatus: row.sla_status || null,
    slaMinutesRemaining: row.sla_minutes_remaining ?? null,
    messagingPolicyState: row.messaging_policy_state || null,
    lastContentType: row.last_message_content_type || null,
    lastStatus: row.last_message_status || null,
    pinnedAt: row.pinned_at || null,
    mutedUntil: row.muted_until || null,
    archivedAt: row.archived_at || null,
    markedUnread: Boolean(row.marked_unread),
    avatarUrl: row.customer_avatar_url || row.customer_profile_photo_url || row.profile_photo_url || row.avatar_url || null,
    about: row.customer_about || row.about || row.customer_bio || row.bio || "",
    hasStory: Boolean(row.has_story || row.story_available || row.story?.available),
    folder: row.folder || row.inbox_folder || row.category || (channel?.id === "instagram" ? "primary" : undefined),
    messages: [],
  };
}


