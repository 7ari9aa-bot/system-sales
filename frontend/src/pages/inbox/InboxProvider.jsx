import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { previewLines, toDisplay } from "@/components/inbox/whatsapp/interactiveForm";
import { useLocation, useNavigate } from "react-router-dom";
import { readSignalBody, supportsReadSignal } from "@/components/inbox/whatsapp/readSignal";
import { visibleRows } from "@/components/inbox/whatsapp/chatListState";
import { CHANNELS, getChannel } from "@/lib/channels";
import { api } from "@/lib/api";
import { subscribeRealtime } from "@/lib/realtimeHub";
import { channelFromSearch, conversationFromSearch, inboxPathFor, inboxPathWithConversation, inboxPathWithListState, listStateFromSearch } from "./channelFromSearch";
import { useInstagramPosts } from "@/hooks/useInstagramPosts";
import { useProfileBackfill } from "@/hooks/useProfileBackfill";
import { appendLocalMessage, retryMessage, sendReaction, sendReply, setMyReaction } from "@/lib/inboxSend";
import { previewLine } from "@/lib/inboxPreview";
import {
  adjustAssignmentCounts,
  applyAssignmentToMap,
  applyOpenRowToMap,
  assignmentVersionsChanged,
  createAssigneeLoader,
  preserveNewerAssignments,
  requestAssignment,
} from "@/lib/inboxAssignment";
import { formatBubbleTime, formatListTime } from "@/lib/dates";
import { customerInitials } from "@/lib/customerIdentity";
import { normalizeSearch } from "@/components/inbox/whatsapp/chatListState";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { isDemoConversation, loadDemoInbox, loadDemoInstagramPosts, saveDemoInstagramPosts, saveDemoInbox } from "@/lib/inboxDemoData";


const INBOX_PAGE_SIZE = 50;
const MESSAGE_PAGE_SIZE = 50;
const CHAT_LIST_MIN_WIDTH = 280;
const CHAT_LIST_MAX_WIDTH = 560;
const CHAT_PANE_MIN_WIDTH = 360;
const CHAT_LIST_DEFAULT_WIDTH = 350;
const CHAT_LIST_WIDTH_STORAGE_KEY = "fihrist:inboxChatListWidth";
// Per-user keys (B-33): a shared machine must not leak one member's layout/themes to the next.
const userKey = (base, userId) => (userId ? `${base}:${userId}` : base);
const MESSENGER_THEME_STORAGE_KEY = "fihrist:messengerChatThemes";
const WHATSAPP_AVATAR_COLORS = ["#f3d7c5", "#ddd9f2", "#d4e9dd", "#f2dce0", "#d6e6f4", "#efe8c9", "#dce2ef"];

function clampChatListWidth(value, max = CHAT_LIST_MAX_WIDTH) {
  return Math.min(max, Math.max(CHAT_LIST_MIN_WIDTH, Math.round(value)));
}

function isDemoConversationRow(row) {
  return isDemoConversation(row?.id);
}

function whatsappAvatarColor(value) {
  const key = String(value || "contact");
  let hash = 0;
  for (let index = 0; index < key.length; index += 1) hash = (hash * 31 + key.charCodeAt(index)) | 0;
  return WHATSAPP_AVATAR_COLORS[(hash >>> 0) % WHATSAPP_AVATAR_COLORS.length];
}

// B-19: one formatter for list + bubbles (lib/dates). List rows older than
// today say أمس/weekday/date; bubbles always show the clock time.
function displayTime(value, lang = "ar") {
  return formatBubbleTime(value, lang);
}

// Localized fallback errors (B-20): a server message wins, otherwise the
// owner's language — never a hard-coded English sentence in an Arabic UI.
function errText(error, lang, ar, en) {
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

function mergeConversations(existing, fresh) {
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
function encodeAfterCursor(createdAt, id) {
  const payload = JSON.stringify({ created_at: createdAt, id });
  return btoa(payload).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function toMessage(message, lang = "ar") {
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

function toConversation(row, channel, t, lang = "ar") {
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


const InboxContext = createContext(null);

export function useInbox() {
  const value = useContext(InboxContext);
  if (!value) throw new Error("useInbox must be used inside <InboxProvider>");
  return value;
}

export { CHAT_LIST_MIN_WIDTH, CHAT_LIST_MAX_WIDTH };

/** Owns every piece of inbox state (conversations, channels, approvals, sending).
 *  Mounted once above /inbox and /instagram/* so switching page keeps the data. */
export function InboxProvider({ children }) {
  const t = useT();
  const { lang } = useI18n();
  const { user } = useAuth();
  const demoAccount = String(user?.email || "").toLowerCase() === "dmin@revenueosapp.com";
  const location = useLocation();
  const navigate = useNavigate();
  const forcedChannel = location.pathname.startsWith("/instagram") ? "instagram" : location.pathname.startsWith("/facebook") ? "facebook" : null;
  // Latest list state, updated synchronously by every setter: composing
  // navigates from render closures resurrected the old ?q= (clear-all and
  // channel switch each navigated twice, the stale second one won).
  const listStateRef = useRef(listStateFromSearch(location.search));
  // The conversation on screen right now, mirrored for the callbacks that
  // run before `current` is computed below (filter/search setters, the
  // server page loader). Switching a filter must never change which
  // conversation is open: the setters pin this id, and a filtered server
  // replace keeps its row (see loadChannelPage).
  const openConversationIdRef = useRef(null);
  const [storedChannel, setStoredChannel] = useState(() => channelFromSearch(location.search) || "whatsapp");
  const activeChannel = forcedChannel || storedChannel;
  const setActiveChannel = (id) => {
    // A search/filter typed on one channel must not silently filter the next.
    listStateRef.current = { filter: "all", query: "", folder: "primary" };
    setQueryState("");
    setFilterState("all");
    setLocalActiveId(null);
    setMobileChatOpen(false);
    setInstagramFolderState("primary");
    // Original shape: Instagram and Facebook have their own pages.
    if (id === "instagram" && forcedChannel !== "instagram") { setStoredChannel("instagram"); navigate("/instagram/direct/inbox"); return; }
    if (id === "facebook" && forcedChannel !== "facebook") { setStoredChannel("facebook"); navigate("/facebook/posts"); return; }
    setStoredChannel(id);
    if (location.pathname.startsWith("/inbox")) {
      navigate(inboxPathFor(id, location.search), { replace: true });
    } else if (forcedChannel) {
      navigate(inboxPathFor(id));
    }
  };
  // Back/forward and pasted links change the address without remounting:
  // the channel follows the URL, not the first render's memory of it.
  useEffect(() => {
    if (!location.pathname.startsWith("/inbox")) return;
    const fromUrl = channelFromSearch(location.search) || "whatsapp";
    setStoredChannel((previous) => (previous === fromUrl ? previous : fromUrl));
  }, [location.pathname, location.search]);
  const [instagramPosts, setInstagramPosts] = useState([]);
  const [instagramMode, setInstagramMode] = useState("comments");
  const [chatListWidth, setChatListWidth] = useState(() => {
    if (typeof window === "undefined") return CHAT_LIST_DEFAULT_WIDTH;
    try {
      const saved = Number(window.localStorage.getItem(userKey(CHAT_LIST_WIDTH_STORAGE_KEY, user?.id)));
      return Number.isFinite(saved) && saved >= CHAT_LIST_MIN_WIDTH
        ? clampChatListWidth(saved)
        : CHAT_LIST_DEFAULT_WIDTH;
    } catch {
      return CHAT_LIST_DEFAULT_WIDTH;
    }
  });
  const [isResizingChatList, setIsResizingChatList] = useState(false);
  const [messengerThemes, setMessengerThemes] = useState(() => {
    if (typeof window === "undefined") return {};
    try {
      const saved = JSON.parse(window.localStorage.getItem(userKey(MESSENGER_THEME_STORAGE_KEY, user?.id)) || "{}");
      return saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
    } catch {
      return {};
    }
  });
  const inboxSplitRef = useRef(null);
  const resizePointerRef = useRef(null);
  const [mobileChatOpen, setMobileChatOpen] = useState(false);
  const [localActiveId, setLocalActiveId] = useState(null);
  const urlConversationId = (location.pathname.match(/^\/instagram\/direct\/t\/([^/]+)/) || [])[1]
    || (location.pathname.startsWith("/inbox") ? conversationFromSearch(location.search) : null);
  const activeId = urlConversationId || localActiveId;
  const setActiveId = (id) => {
    setLocalActiveId(id);
    // On the Instagram pages the open chat lives in the address, so back/refresh keep your place.
    if (forcedChannel && location.pathname.startsWith("/instagram/direct")) {
      navigate(id ? `/instagram/direct/t/${encodeURIComponent(id)}` : "/instagram/direct/inbox");
    } else if (location.pathname.startsWith("/inbox")) {
      // The open conversation lives in the address too, so a shared or
      // refreshed link reopens the same chat, not the first row.
      navigate(inboxPathWithConversation(location.search, id), { replace: true });
    }
  };
  const initialList = listStateFromSearch(location.search);
  const [instagramFolder, setInstagramFolderState] = useState(initialList.folder);
  const [filter, setFilterState] = useState(initialList.filter);
  const [query, setQueryState] = useState(initialList.query);
  // Filter/search/folder are part of the address (like channel/conversation):
  // refresh, share and back/forward reopen the exact list the owner left.
  const syncListUrl = (next) => {
    listStateRef.current = { ...listStateRef.current, ...next };
    if (!location.pathname.startsWith("/inbox")) return;
    navigate(inboxPathWithListState(location.search, listStateRef.current), { replace: true });
  };
  // Pin the open conversation before the list view changes: with no id in
  // the address, `current` is the first row, so a filter/search switch
  // would silently open a different chat (and the debounced server replace
  // then dropped the old one from the map entirely). Pinning is local only
  // — the address keeps saying exactly what it said.
  const pinOpenConversation = () => {
    if (!activeId && openConversationIdRef.current) {
      setLocalActiveId(openConversationIdRef.current);
    }
  };
  const setFilter = (value) => { pinOpenConversation(); setFilterState(value); syncListUrl({ filter: value }); };
  const setQuery = (value) => { pinOpenConversation(); setQueryState(value); syncListUrl({ query: value }); };
  const setInstagramFolder = (value) => { setInstagramFolderState(value); syncListUrl({ folder: value }); };
  useEffect(() => {
    if (!location.pathname.startsWith("/inbox")) return;
    const fromUrl = listStateFromSearch(location.search);
    listStateRef.current = fromUrl;
    setFilterState((prev) => (prev === fromUrl.filter ? prev : fromUrl.filter));
    setQueryState((prev) => (prev === fromUrl.query ? prev : fromUrl.query));
    setInstagramFolderState((prev) => (prev === fromUrl.folder ? prev : fromUrl.folder));
  }, [location.pathname, location.search]);
  const [telegramListScrolling, setTelegramListScrolling] = useState(false);
  const telegramListScrollTimerRef = useRef(null);
  const [convMap, setConvMap] = useState(() => Object.fromEntries(CHANNELS.map((ch) => [ch.id, []])));
  const [channelStatus, setChannelStatus] = useState(null);
  const [channelStatusFailed, setChannelStatusFailed] = useState(false);
  const [approvals, setApprovals] = useState([]);
  const [approvalLoadError, setApprovalLoadError] = useState("");
  const [loadingInbox, setLoadingInbox] = useState(true);
  const [inboxLoadError, setInboxLoadError] = useState("");
  const [inboxMoreError, setInboxMoreError] = useState("");
  const [cursorByChannel, setCursorByChannel] = useState({});
  const [countsByChannel, setCountsByChannel] = useState({});
  const inboxCursor = cursorByChannel[activeChannel] || null;
  const [loadingMoreInbox, setLoadingMoreInbox] = useState(false);
  const loadingMoreInboxRef = useRef(false);
  const [inboxRetryAttempt, setInboxRetryAttempt] = useState(0);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [loadingOlderMessages, setLoadingOlderMessages] = useState(false);
  const loadingOlderMessagesRef = useRef(false);
  const [messageCursor, setMessageCursor] = useState(null);
  const [messagesError, setMessagesError] = useState(null);
  const [messageRetryAttempt, setMessageRetryAttempt] = useState(0);
  const [sendingIds, setSendingIds] = useState(() => new Set());
  const [assignees, setAssignees] = useState([]);
  const [assigneesError, setAssigneesError] = useState("");
  const [assigningIds, setAssigningIds] = useState(() => new Set());
  const [closingIds, setClosingIds] = useState(() => new Set());
  // One version per conversation, bumped when the server confirms an
  // assignment made here. List/poll answers snapshot it when they leave;
  // an answer that left before the confirmation must not write the old
  // assignee (or the old counts) back over it when it lands.
  const assignmentVersionRef = useRef(new Map());
  const openRowRequestRef = useRef(0);
  const [pendingDecision, setPendingDecision] = useState(false);
  const [error, setError] = useState(null);
  const activeMessageRequestRef = useRef({ conversationId: null, channelId: null });

  const updateChatListWidth = (nextWidth) => {
    const containerWidth = inboxSplitRef.current?.getBoundingClientRect().width || window.innerWidth;
    const maxWidth = Math.max(CHAT_LIST_MIN_WIDTH, Math.min(CHAT_LIST_MAX_WIDTH, containerWidth - CHAT_PANE_MIN_WIDTH - 5));
    const next = clampChatListWidth(nextWidth, maxWidth);
    setChatListWidth(next);
    try { window.localStorage.setItem(userKey(CHAT_LIST_WIDTH_STORAGE_KEY, user?.id), String(next)); } catch {}
  };

  const handleResizePointerDown = (event) => {
    if (event.button !== 0 || window.innerWidth < 1024) return;
    event.preventDefault();
    resizePointerRef.current = event.pointerId;
    event.currentTarget.setPointerCapture(event.pointerId);
    setIsResizingChatList(true);
  };

  const handleResizePointerMove = (event) => {
    if (resizePointerRef.current !== event.pointerId || !inboxSplitRef.current) return;
    const bounds = inboxSplitRef.current.getBoundingClientRect();
    updateChatListWidth(event.clientX - bounds.left);
  };

  const finishChatListResize = (event) => {
    if (event && resizePointerRef.current !== event.pointerId) return;
    resizePointerRef.current = null;
    setIsResizingChatList(false);
  };

  const handleResizeKeyDown = (event) => {
    const step = event.shiftKey ? 40 : 16;
    if (event.key === "ArrowRight") {
      event.preventDefault();
      updateChatListWidth(chatListWidth + step);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      updateChatListWidth(chatListWidth - step);
    } else if (event.key === "Home") {
      event.preventDefault();
      updateChatListWidth(CHAT_LIST_MIN_WIDTH);
    } else if (event.key === "End") {
      event.preventDefault();
      updateChatListWidth(CHAT_LIST_MAX_WIDTH);
    }
  };

  useEffect(() => {
    try { window.localStorage.setItem(userKey(MESSENGER_THEME_STORAGE_KEY, user?.id), JSON.stringify(messengerThemes)); } catch {}
  }, [messengerThemes, user?.id]);

  // B-05: paging is PER CHANNEL. One global first-50 across all channels
  // starved quiet channels behind a busy WhatsApp, and search/filter/counts
  // only saw that slice. Each channel now pages its own server list; search
  // and the waiting/unread/approval/mine/unassigned filters are server
  // predicates; rail badges come from the server counts in the response.
  const channelParams = useCallback((channelId, { cursor = null, search = "", viewFilter = "all" } = {}) => {
    const params = new URLSearchParams({ limit: String(INBOX_PAGE_SIZE), channel: channelId });
    if (cursor) params.set("cursor", cursor);
    if (search.trim()) params.set("search", search.trim());
    if (viewFilter === "waiting") params.set("waiting_only", "true");
    if (viewFilter === "unread") params.set("unread_only", "true");
    if (viewFilter === "approvals") params.set("status", "waiting_approval");
    if (viewFilter === "mine" && user?.id) params.set("assignee_user_id", user.id);
    if (viewFilter === "unassigned") params.set("unassigned", "true");
    return params;
  }, [user?.id]);

  // Per-channel request sequence: a slow filtered/search answer for a
  // view the owner already left must not land after the newer answer and
  // leak that filter's rows into the channel (live20). Only the latest
  // request per channel may write convMap/cursor/counts.
  const channelRequestRef = useRef({});
  // Channels whose first page (archived included) has loaded: only the
  // VISIBLE channel loads at boot (was all six + six archived pages =
  // 12 requests before first paint); switching loads the rest on
  // demand through the view effect, and counts in every response keep
  // the other channels' badges honest meanwhile.
  const loadedChannelsRef = useRef(new Set());
  const convMapRef = useRef({});
  convMapRef.current = convMap;
  const loadChannelPage = useCallback(async (channelId, { cursor = null, replace = false, search = "", viewFilter = "all" } = {}) => {
    const requestSeq = (channelRequestRef.current[channelId] || 0) + 1;
    channelRequestRef.current[channelId] = requestSeq;
    // The assignment generation this answer belongs to: an assignment the
    // server confirms while the request is in flight is newer than
    // anything this answer can say about that conversation.
    const assignmentVersionsAtStart = new Map(assignmentVersionRef.current);
    const params = channelParams(channelId, { cursor, search, viewFilter });
    const activeRequest = api(`/inbox?${params.toString()}`);
    // Archived rows ride along on an unfiltered first page so the Archived
    // view is complete; a search/filter answer must not be polluted by them.
    const archivedRequest = !cursor && !search.trim() && viewFilter === "all"
      && !loadedChannelsRef.current.has(channelId)
      ? api(`/inbox?${new URLSearchParams({ limit: String(INBOX_PAGE_SIZE), channel: channelId, archived: "true" }).toString()}`).catch(() => null)
      : null;
    const response = await activeRequest;
    const archivedResponse = archivedRequest ? await archivedRequest : null;
    if (channelRequestRef.current[channelId] !== requestSeq) return null;
    // Counts from an answer that left before a confirmed assignment are
    // the old mine/unassigned split; the assignment already adjusted the
    // chips from the server's answer, and the next poll re-reads them.
    if (response?.counts
      && !assignmentVersionsChanged(assignmentVersionsAtStart, assignmentVersionRef.current)) {
      setCountsByChannel(response.counts);
    }
    const seen = new Set();
    const rows = [];
    for (const row of [...(response?.items ?? []), ...(archivedResponse?.items ?? [])]) {
      if (seen.has(row.id)) continue;
      seen.add(row.id);
      rows.push(toConversation(row, getChannel(channelId), t, lang));
    }
    setConvMap((previous) => {
      const existing = previous[channelId] || [];
      // Rows assigned here since this answer left keep the assignee the
      // server confirmed; every other field still refreshes.
      const freshRows = preserveNewerAssignments(
        rows, existing, assignmentVersionsAtStart, assignmentVersionRef.current,
      );
      const demoRows = demoAccount ? loadDemoInbox()[channelId] || [] : [];
      const next = replace
        ? mergeConversations([...demoRows, ...existing.filter((r) => !demoRows.some((d) => d.id === r.id))], freshRows)
        : mergeConversations(existing, [...existing.filter((r) => !freshRows.some((n) => n.id === r.id)), ...freshRows]);
      // A replace under search/filter is the server's answer for that view:
      // rows outside it must disappear, not linger from the unfiltered list.
      // The one exception is the conversation on screen: switching to
      // «المسندة إليّ» (or a poll landing after it was reassigned away)
      // must never swap the open chat for the filter's first row, so its
      // row — messages included — survives the replace. The list itself
      // still filters it out locally; only the open pane reads it.
      const finalRows = replace && (search.trim() || viewFilter !== "all")
        ? (() => {
            const mapped = freshRows.map((row) => {
              const old = existing.find((r) => r.id === row.id);
              return old?.messages?.length ? { ...row, messages: old.messages } : row;
            });
            const openId = openConversationIdRef.current;
            const openRow = openId && !mapped.some((row) => row.id === openId)
              ? existing.find((row) => row.id === openId)
              : null;
            return openRow ? [...mapped, openRow] : mapped;
          })()
        : next;
      return { ...previous, [channelId]: finalRows };
    });
    if (!cursor && !search.trim() && viewFilter === "all") {
      loadedChannelsRef.current.add(channelId);
    }
    const nextCursor = response?.next_cursor ?? null;
    setCursorByChannel((previous) => ({ ...previous, [channelId]: nextCursor }));
    return nextCursor;
  }, [channelParams, demoAccount, lang, t]);

  const activeChannelRef = useRef(activeChannel);
  activeChannelRef.current = activeChannel;
  const loadInboxPage = useCallback(async ({ replace = false } = {}) => {
    const visible = activeChannelRef.current;
    const targets = visible === "all"
      ? CHANNELS.map((channel) => channel.id)
      : [...new Set([visible, ...loadedChannelsRef.current])];
    const results = await Promise.allSettled(
      targets.map((channelId) => loadChannelPage(channelId, { replace })),
    );
    const failed = results.find((r) => r.status === "rejected");
    if (failed && results.every((r) => r.status === "rejected")) throw failed.reason;
    return null;
  }, [loadChannelPage]);

  const reloadInbox = useCallback(async () => loadInboxPage({ replace: true }), [loadInboxPage]);

  useEffect(() => {
    if (demoAccount) setConvMap(loadDemoInbox());
  }, [demoAccount]);

  useEffect(() => {
    setInstagramPosts(demoAccount ? loadDemoInstagramPosts() : []);
  }, [demoAccount]);

  useEffect(() => () => clearTimeout(telegramListScrollTimerRef.current), []);

  const loadMoreConversations = useCallback(async () => {
    if (activeChannel === "all") return;
    const cursor = cursorByChannel[activeChannel];
    if (!cursor || loadingMoreInboxRef.current) return;
    loadingMoreInboxRef.current = true;
    setLoadingMoreInbox(true);
    setInboxMoreError("");
    try {
      await loadChannelPage(activeChannel, { cursor, search: query, viewFilter: filter });
    } catch (e) {
      setInboxMoreError(errText(e, lang, "تعذر تحميل المزيد من المحادثات.", "Could not load more conversations."));
    } finally {
      loadingMoreInboxRef.current = false;
      setLoadingMoreInbox(false);
    }
  }, [activeChannel, cursorByChannel, filter, lang, loadChannelPage, query]);

  const reloadApprovals = useCallback(async () => {
    const response = await api("/ai/approvals?status=PENDING");
    setApprovals(Array.isArray(response?.items) ? response.items : []);
    setApprovalLoadError("");
  }, []);

  useEffect(() => {
    let alive = true;
    setLoadingInbox(true);
    setInboxLoadError("");
    setError(null);
    api("/channels/status")
      .then((rows) => {
        if (!alive) return;
        setChannelStatusFailed(false);
        setChannelStatus(Array.isArray(rows) ? rows : []);
      })
      .catch(() => {
        // Degraded, NOT locked: when the status service is unreachable
        // (session still settling on a first visit, timeout, transient 5xx)
        // the inbox must fall back to what the conversations themselves
        // prove — the pre-owner-console behavior. Locking every tile hid
        // real messages (regression reported 2026-11-04).
        if (!alive) return;
        setChannelStatusFailed(true);
        setChannelStatus([]);
      });
    api("/ai/approvals?status=PENDING")
      .then((response) => {
        if (!alive) return;
        setApprovals(Array.isArray(response?.items) ? response.items : []);
        setApprovalLoadError("");
      })
      .catch((e) => alive && setApprovalLoadError(errText(e, lang, "تعذر تحميل الموافقات المعلّقة.", "Could not load pending approvals.")));
    setInboxMoreError("");
    loadInboxPage({ replace: true })
      .then(() => { if (alive) setInboxLoadError(""); })
      .catch((e) => alive && setInboxLoadError(errText(e, lang, "تعذر تحميل المحادثات.", "Could not load the inbox.")))
      .finally(() => alive && setLoadingInbox(false));
    return () => { alive = false; };
  }, [inboxRetryAttempt, lang, loadInboxPage]);

  const channels = useMemo(() => {
    if (demoAccount) return CHANNELS.map((channel) => ({ ...channel, connected: true, locked: false, readOnlyPreview: false }));
    const byProvider = new Map((channelStatus || []).map((row) => [row.provider, row]));
    const haveConversations = new Set(
      Object.entries(convMap).filter(([, rows]) => rows.length > 0).map(([channelId]) => channelId)
    );
    return CHANNELS.map((channel) => {
      const status = byProvider.get(channel.id);
      if (channelStatusFailed && !status) {
        // Status service unreachable — degrade to conversation-derived truth.
        // The token state is unknown here, not ok: the service that knows
        // it is the one that failed.
        return {
          ...channel,
          connected: haveConversations.has(channel.id),
          locked: false,
          readOnlyPreview: false,
          lifecycle: "unknown",
          webhookStatus: "unknown",
          tokenState: "unknown",
          tokenExpiresAt: null,
        };
      }
      // Status not loaded yet is UNKNOWN, never "disconnected": showing a
      // lock (and ejecting clicks to settings) before the answer lands
      // told connected shops their WhatsApp was gone.
      if (channelStatus === null) {
        return { ...channel, connected: false, locked: false, readOnlyPreview: false, statusLoading: true, lifecycle: "loading", webhookStatus: "loading", tokenState: "unknown", tokenExpiresAt: null };
      }
      const connected = Boolean(status?.connected && status?.enabled_for_me);
      // HAMED 2026-12-25: his test shop carries seeded demo conversations
      // ("[تجريبي] …") on every channel, and he ordered ALL restrictions
      // lifted on that account. A channel carrying the seed opens fully
      // unlocked — composer, send, react, retry all work; the backend
      // stores those messages locally (demo marker) with no provider
      // delivery. Scoped by the seed itself: no other account is
      // affected, and removing the seed restores every restriction.
      const demoUnlocked = (convMap[channel.id] || []).some(
        (row) => String(row.customer || "").startsWith("[تجريبي]")
      );
      const readOnlyPreview = false;
      return {
        ...channel,
        connected: connected || demoUnlocked,
        demoUnlocked,
        readOnlyPreview,
        locked: demoUnlocked ? false : (status ? Boolean(status.locked) : true),
        lifecycle: status?.lifecycle || "not_connected",
        webhookStatus: status?.webhook_status || "not_connected",
        // When the provider token is about to die (or already did), the owner
        // should see it here before the first failed send, not after.
        tokenState: status?.token_state || "unknown",
        tokenExpiresAt: status?.token_expires_at || null,
      };
    });
  }, [channelStatus, channelStatusFailed, convMap, demoAccount]);

  // Original behaviour: landing on a disconnected channel opens the first
  // connected one instead of an empty, locked screen.
  useEffect(() => {
    if (!channelStatus || forcedChannel || !location.pathname.startsWith("/inbox")) return;
    // Status can land before the first conversation page: ejecting a
    // WhatsApp/Telegram landing then would throw away a read-only
    // preview that is about to exist. Wait for the inbox load to settle.
    if (loadingInbox && (activeChannel === "whatsapp" || activeChannel === "telegram")) return;
    const selected = channels.find((channel) => channel.id === activeChannel);
    // A read-only preview channel (demo data, not connected) is a real
    // destination the owner chose — never eject him to another channel.
    if (selected?.connected || selected?.readOnlyPreview) return;
    const firstConnected = channels.find((channel) => channel.connected);
    if (firstConnected && firstConnected.id !== activeChannel) setActiveChannel(firstConnected.id);
    // setActiveChannel is recreated each render; channel/status drive this.
  }, [activeChannel, channels, channelStatus, forcedChannel, loadingInbox, location.pathname]);

  // Server search/filter for the active channel (B-05/B-18/B-34), debounced.
  // The unfiltered first pages for every channel already loaded on mount, so
  // only a changed view fetches; returning to all/no-search refetches to
  // restore the full list the search answer replaced.
  const viewKeyRef = useRef(null);
  useEffect(() => {
    if (demoAccount || loadingInbox) return undefined;
    const key = `${activeChannel}|${filter}|${query.trim()}`;
    if (viewKeyRef.current === null) { viewKeyRef.current = key; return undefined; }
    if (viewKeyRef.current === key) return undefined;
    const id = window.setTimeout(() => {
      viewKeyRef.current = key;
      (activeChannel === "all"
        ? Promise.allSettled(CHANNELS.map((ch) => loadChannelPage(ch.id, { replace: true, search: query, viewFilter: filter })))
        : loadChannelPage(activeChannel, { replace: true, search: query, viewFilter: filter }))
        .catch((e) => setInboxMoreError(errText(e, lang, "تعذر تحديث قائمة المحادثات.", "Could not refresh the conversation list.")));
    }, 300);
    return () => window.clearTimeout(id);
  }, [activeChannel, demoAccount, filter, lang, loadChannelPage, loadingInbox, query]);

  // B-06: live updates. The realtime hub announces a stored message /
  // conversation change the moment the server commits it, and the same
  // refresh the poll used to run fires immediately (the hub coalesces a
  // burst into one). The 15s poll stays as the fallback for a dropped
  // stream — it is no longer the delivery path, so a message no longer
  // waits out half a poll interval (7.5s average) in an open inbox.
  // Merges preserve loaded pages, messages and local echoes.
  const pollStateRef = useRef({});
  pollStateRef.current = { activeChannel, filter, query, demoAccount };
  useEffect(() => {
    const tick = (channelHint = null, { realtime = false } = {}) => {
      if (document.visibilityState !== "visible") return;
      const state = pollStateRef.current;
      if (state.demoAccount) return;
      if (state.activeChannel === "all") {
        CHANNELS.forEach((ch) => loadChannelPage(ch.id, { replace: true, search: state.query, viewFilter: state.filter }).catch(() => {}));
      } else {
        loadChannelPage(state.activeChannel, { replace: true, search: state.query, viewFilter: state.filter }).catch(() => {});
        // A message on another channel still moves its unread count.
        if (channelHint && channelHint !== state.activeChannel
          && CHANNELS.some((ch) => ch.id === channelHint)) {
          loadChannelPage(channelHint, { replace: true }).catch(() => {});
        }
      }
      // Approvals ride the 15s poll/reconnect, not every realtime
      // frame: a busy channel was refetching the approval queue per
      // message (perf majors 2026-12-25).
      if (!realtime) reloadApprovals().catch(() => {});
      const open = activeMessageRequestRef.current;
      if (open.conversationId && !isDemoConversation(open.conversationId)) {
        // The open row itself, read back by id: when the current filter
        // excludes it (a colleague reassigned it away, it was archived),
        // the list answer above preserves the row verbatim — without this
        // read its header would keep the old assignee until the filter
        // changed. Only the row's fields move; the open conversation and
        // its loaded messages stay. Sequenced like the list, and an
        // assignment confirmed here while the read was in flight keeps
        // its assignee over this answer's older snapshot.
        const openRowSeq = realtime && !state.query.trim() && state.filter === "all"
          ? null
          : (openRowRequestRef.current += 1);
        const assignmentVersionsAtStart = new Map(assignmentVersionRef.current);
        (openRowSeq === null ? Promise.resolve(null) : api(`/inbox?${new URLSearchParams({ conversation_id: open.conversationId, limit: "1" }).toString()}`))
          .then((response) => {
            if (!response) return;
            if (openRowRequestRef.current !== openRowSeq) return;
            const row = (response?.items || []).find((item) => item.id === open.conversationId);
            if (!row) return;
            const freshRow = toConversation(row, getChannel(open.channelId), t, lang);
            setConvMap((previous) => applyOpenRowToMap(
              previous, open.channelId, freshRow,
              assignmentVersionsAtStart, assignmentVersionRef.current,
            ));
          })
          .catch(() => {});
        const openRow = (convMapRef.current[open.channelId] || [])
          .find((row) => row.id === open.conversationId);
        const lastServer = realtime
          ? [...(openRow?.messages || [])].reverse()
              .find((m) => m.createdAt && !m.unsaved && /^[0-9a-f-]{36}$/i.test(String(m.id)))
          : null;
        const messagesPath = lastServer
          ? `/conversations/${open.conversationId}/messages?limit=${MESSAGE_PAGE_SIZE}&after_cursor=${encodeAfterCursor(lastServer.createdAt, lastServer.id)}`
          : `/conversations/${open.conversationId}/messages?limit=${MESSAGE_PAGE_SIZE}`;
        api(messagesPath)
          .then((response) => {
            const fresh = (response?.items || []).map((m) => toMessage(m, lang));
            if (lastServer) {
              // Delta: append only what is new; the full poll still
              // reconciles ticks/reactions/edits on older messages.
              if (!fresh.length) return;
              setConvMap((previous) => ({
                ...previous,
                [open.channelId]: (previous[open.channelId] || []).map((row) => {
                  if (row.id !== open.conversationId) return row;
                  const known = new Set((row.messages || []).map((m) => m.id));
                  const added = fresh.filter((m) => !known.has(m.id));
                  return added.length
                    ? { ...row, messages: [...(row.messages || []), ...added] }
                    : row;
                }),
              }));
              return;
            }
            setConvMap((previous) => ({
              ...previous,
              [open.channelId]: (previous[open.channelId] || []).map((row) => {
                if (row.id !== open.conversationId) return row;
                const freshIds = new Set(fresh.map((m) => m.id));
                const older = (row.messages || []).filter(
                  (m) => !freshIds.has(m.id) && (!fresh.length || String(m.createdAt || "") < String(fresh[0].createdAt || "")),
                );
                const localEchoes = (row.messages || []).filter(
                  (m) => !freshIds.has(m.id) && (m.unsaved || String(m.createdAt || "") > String(fresh.at(-1)?.createdAt || "")),
                );
                const localById = new Map((row.messages || []).map((m) => [m.id, m]));
                const mergedFresh = fresh.map((m) => {
                  const local = localById.get(m.id);
                  if (!local) return m;
                  return {
                    ...m,
                    ...(local.myReaction && !m.myReaction ? { myReaction: local.myReaction, reactions: local.reactions } : {}),
                    ...(local.quickReplies?.length && !m.quickReplies?.length ? { quickReplies: local.quickReplies } : {}),
                  };
                });
                return { ...row, messages: [...older, ...mergedFresh, ...localEchoes] };
              }),
            }));
          })
          .catch(() => {});
      }
    };
    const id = window.setInterval(() => tick(), 15000);
    const unsubscribe = subscribeRealtime(
      ["message.events", "conversation.events"],
      (frame) => tick(frame?.payload?.channel || null, { realtime: true }),
      { onReconnect: () => tick(), minIntervalMs: 1000 },
    );
    // Messages that landed while the tab was hidden show the moment it
    // is looked at again, not at the next poll.
    const onVisible = () => { if (document.visibilityState === "visible") tick(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(id);
      unsubscribe();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lang, loadChannelPage, reloadApprovals, t]);

  // Customers page deep-link: /inbox?customer=<id> opens that customer's
  // conversation (B-30), fetching it directly when it is not on a loaded page.
  const customerParam = new URLSearchParams(location.search).get("customer");
  const customerJumpRef = useRef(null);
  useEffect(() => {
    if (!customerParam || demoAccount || customerJumpRef.current === customerParam) return;
    customerJumpRef.current = customerParam;
    api(`/inbox?${new URLSearchParams({ customer_id: customerParam, limit: "10" }).toString()}`)
      .then((response) => {
        const row = (response?.items || [])[0];
        if (!row) {
          setError(lang === "ar" ? "لا توجد محادثة لهذا العميل بعد." : "This customer has no conversation yet.");
          return;
        }
        const channelId = row.channel || "webchat";
        const conversation = toConversation(row, getChannel(channelId), t, lang);
        setConvMap((previous) => ({
          ...previous,
          [channelId]: mergeConversations(previous[channelId] || [], [conversation]),
        }));
        setStoredChannel(channelId);
        setLocalActiveId(conversation.id);
        setMobileChatOpen(true);
      })
      .catch((e) => setError(errText(e, lang, "تعذر فتح محادثة العميل.", "Could not open the customer's conversation.")));
  }, [customerParam, demoAccount, lang, t]);

  const isWhatsApp = activeChannel === "whatsapp";
  const isTelegram = activeChannel === "telegram";
  const isMessenger = activeChannel === "messenger";
  const isFacebook = activeChannel === "facebook";
  const isInstagram = activeChannel === "instagram";
  // Real posts and comments for a real account; the demo account keeps its local sample data.
  const igLive = useInstagramPosts({ enabled: isInstagram && !demoAccount, lang });
  useProfileBackfill({ rows: convMap.instagram, enabled: isInstagram && !demoAccount, reload: reloadInbox });
  const isAllChannels = activeChannel === "all";
  const allConversations = isAllChannels
    ? [...new Map(CHANNELS.flatMap((ch) => convMap[ch.id] || []).map((row) => [row.id, row])).values()]
        .sort((a, b) => new Date(b.lastAt || 0) - new Date(a.lastAt || 0))
    : convMap[activeChannel] || [];
  const approvalsByConversation = useMemo(() => {
    const map = new Map();
    for (const approval of approvals || []) {
      if (!approval.conversation_id) continue;
      const list = map.get(approval.conversation_id) || [];
      list.push(approval);
      map.set(approval.conversation_id, list);
    }
    return map;
  }, [approvals]);

  const conversations = useMemo(() => allConversations.map((conversation) => ({
    ...conversation,
    approval: approvalsByConversation.get(conversation.id)?.[0] || null,
    approvalCount: approvalsByConversation.get(conversation.id)?.length || 0,
    status: approvalsByConversation.has(conversation.id) ? "approval" : conversation.status,
  })), [allConversations, approvalsByConversation]);

  // Filter counts are the server's whole-inbox counts for this channel
  // (summed across channels in the all-channels view), never page sums.
  const filterCounts = isAllChannels
    ? Object.values(countsByChannel).reduce((sum, counts) => ({
        unread: (sum.unread || 0) + (counts?.unread || 0),
        unread_chats: (sum.unread_chats || 0) + (counts?.unread_chats ?? counts?.unread ?? 0),
        total: (sum.total || 0) + (counts?.total || 0),
        waiting: (sum.waiting || 0) + (counts?.waiting || 0),
        approvals: (sum.approvals || 0) + (counts?.approvals || 0),
        mine: (sum.mine || 0) + (counts?.mine || 0),
        unassigned: (sum.unassigned || 0) + (counts?.unassigned || 0),
      }), {})
    : countsByChannel[activeChannel];
  const FILTERS = [
    { id: "all", label: t("inbox.filter.all"), count: filterCounts?.total },
    { id: "unread", label: lang === "ar" ? "غير مقروءة" : "Unread", count: filterCounts?.unread_chats ?? filterCounts?.unread },
    { id: "waiting", label: t("inbox.filter.waiting"), count: filterCounts?.waiting },
    { id: "approvals", label: t("inbox.filter.approvals"), count: filterCounts?.approvals },
    { id: "mine", label: lang === "ar" ? "المسندة إليّ" : "Mine", count: filterCounts?.mine },
    { id: "unassigned", label: lang === "ar" ? "غير مسندة" : "Unassigned", count: filterCounts?.unassigned },
  ];

  // The server already applied search+filter to this channel's list; the
  // local pass only covers demo rows and the instant before the debounced
  // server answer lands, with Arabic-normalized matching incl. phone.
  const filtered = conversations.filter((conversation) => {
    const matchesFilter = filter === "all"
      || (filter === "waiting" && !["closed", "resolved", "waiting_approval", "approval"].includes(conversation.status))
      || (filter === "unread" && (conversation.unread > 0 || conversation.markedUnread))
      || (filter === "approvals" && (Boolean(conversation.approval) || conversation.status === "approval"))
      || (filter === "mine" && conversation.assigneeUserId && conversation.assigneeUserId === user?.id)
      || (filter === "unassigned" && !conversation.assigneeUserId);
    const needle = normalizeSearch(query);
    // Search is by name / phone / handle only — never by preview text.
    const hay = normalizeSearch(`${conversation.customer} ${conversation.phone || ""} ${conversation.handle || ""}`);
    return matchesFilter && (!needle || hay.includes(needle));
  });
  const instagramFolders = [
    { id: "primary", label: lang === "ar" ? "رئيسي" : "Primary" },
    { id: "general", label: lang === "ar" ? "عام" : "General" },
    { id: "requests", label: lang === "ar" ? "طلبات" : "Requests" },
    { id: "archived", label: lang === "ar" ? "المؤرشفة" : "Archived" },
  ];
  // The fallback pool is deliberately NOT the filtered view: switching a
  // tab must never change which conversation is open (or mark the first
  // row of the new filter read and drop ?filter= from the address).
  const visibleWhatsAppRows = useMemo(
    () => visibleRows(conversations, { tab: "all", query: "", archived: false }),
    [conversations],
  );
  const visibleConversations = isInstagram
    ? instagramFolder === "archived"
      ? filtered.filter((conversation) => conversation.archivedAt)
      : filtered.filter((conversation) => !conversation.archivedAt && (conversation.folder || "primary") === instagramFolder)
    : filtered;
  // WhatsApp lists are ordered pinned-first and hide archived chats, so the
  // fallback "first row" must be the first row the person can actually see.
  const currentPool = isWhatsApp ? visibleWhatsAppRows : visibleConversations;
  // On the Instagram pages the open chat comes from the address only: no address, no chat,
  // and a chat in another folder (General, Requests) is still the one that opens.
  // Elsewhere the open chat is resolved from the UNFILTERED rows by id: a
  // filter/search switch (or a poll after reassigning it away) narrows the
  // list, never the pane — the first row is only the landing fallback when
  // nothing is open yet.
  const current = forcedChannel
    ? (activeId ? conversations.find((conversation) => conversation.id === activeId) || null : null)
    : (activeId ? conversations.find((conversation) => conversation.id === activeId) : null)
      || currentPool[0] || null;
  const effectiveChannelId = isAllChannels ? (current?.channel || "webchat") : activeChannel;
  const effectiveChannel = getChannel(effectiveChannelId);
  openConversationIdRef.current = current?.id ?? null;
  activeMessageRequestRef.current = { conversationId: current?.id ?? null, channelId: effectiveChannelId };
  const pendingApproval = current?.approval || null;
  const pendingApprovalCount = current?.approvalCount || 0;
  const connectedCount = channels.filter((item) => item.connected).length;
  const activeChannelReadOnly = Boolean(
    channels.find((item) => item.id === effectiveChannelId)?.readOnlyPreview
  );
  const isReadOnlyChannel = (channelId) => channels.some(
    (item) => item.id === channelId && item.readOnlyPreview
  );
  // HAMED 2026-12-25, his account only: the seeded demo shop
  // (conversations named "[تجريبي] …", seeded 2026-12-25) does not
  // show the duplicate not-connected banners. Scoped by the seed
  // itself, so no other account is affected and removing the seed
  // restores the banners.
  const hideConnectionNotices = (convMap[effectiveChannelId] || []).some(
      (row) => String(row.customer || "").startsWith("[تجريبي]")
    );
  // Server counts over the whole inbox (B-05); loaded-row sums only until
  // the first counts answer lands.
  const unreadByChannel = Object.fromEntries(
    CHANNELS.map((channel) => [
      channel.id,
      countsByChannel[channel.id]?.unread
        ?? (convMap[channel.id] || []).reduce((count, row) => count + row.unread, 0),
    ])
  );
  const instagramAccountIdentity = channelStatus?.find((row) => row.provider === "instagram" && row.connected)?.account_name?.trim() || "";

  // B-12: the auto-opened first conversation is on screen, so it is read —
  // the unread badge must not stay lit while the owner is looking at it.
  const autoReadRef = useRef(new Set());
  const autoReadFilterRef = useRef(filter);
  useEffect(() => {
    // A filter change alone is not opening a chat: the fallback row it
    // surfaces must not be marked read (nor selected, which rewrote the
    // address and lost the filter). Only a conversation that is open
    // without a filter change behind it earns the auto-read.
    const filterChanged = autoReadFilterRef.current !== filter;
    autoReadFilterRef.current = filter;
    if (filterChanged) return;
    if (!current?.id || activeId || current.unread <= 0) return;
    if (autoReadRef.current.has(current.id)) return;
    autoReadRef.current.add(current.id);
    selectConversation(current);
    // selectConversation is stable enough for this one-shot; current identity
    // changes every render, so depend on the id/unread pair only.
  }, [current?.id, current?.unread, activeId, filter]);

  useEffect(() => {
    if (!current?.id) {
      setLoadingMessages(false);
      setMessagesError(null);
      return undefined;
    }
    let alive = true;
    const conversationId = current.id;
    const channelId = current.channel || activeChannel;
    if (isDemoConversation(conversationId)) {
      setLoadingMessages(false);
      setConvMap((previous) => ({
        ...previous,
        [channelId]: (previous[channelId] || []).map((row) =>
          row.id === conversationId ? { ...row, messages: row.messages || [] } : row
        ),
      }));
      return () => { alive = false; };
    }
    setLoadingMessages(true);
    setLoadingOlderMessages(false);
    loadingOlderMessagesRef.current = false;
    setMessageCursor(null);
    setMessagesError(null);
    api(`/conversations/${conversationId}/messages?limit=${MESSAGE_PAGE_SIZE}`)
      .then((response) => {
        if (!alive) return;
        const messages = (response?.items || []).map((m) => toMessage(m, lang));
        setMessageCursor(response?.next_cursor ?? null);
        setConvMap((previous) => ({
          ...previous,
          [channelId]: (previous[channelId] || []).map((row) => {
            if (row.id !== conversationId) return row;
            const freshIds = new Set(messages.map((m) => m.id));
            const localById = new Map((row.messages || []).map((m) => [m.id, m]));
            const merged = messages.map((m) => {
              const local = localById.get(m.id);
              if (!local) return m;
              return {
                ...m,
                ...(local.myReaction && !m.myReaction ? { myReaction: local.myReaction, reactions: local.reactions } : {}),
                ...(local.quickReplies?.length && !m.quickReplies?.length ? { quickReplies: local.quickReplies } : {}),
              };
            });
            const echoes = (row.messages || []).filter(
              (m) => !freshIds.has(m.id) && (m.unsaved || String(m.createdAt || "") > String(messages.at(-1)?.createdAt || "")),
            );
            return { ...row, messages: [...merged, ...echoes] };
          }),
        }));
      })
      .catch((e) => alive && setMessagesError({
        conversationId,
        channelId,
        message: errText(e, lang, "تعذر تحميل رسائل المحادثة.", "Could not load conversation messages."),
      }))
      .finally(() => alive && setLoadingMessages(false));
    return () => { alive = false; };
  }, [activeChannel, current?.id, lang, messageRetryAttempt]);

  const loadOlderMessages = useCallback(async () => {
    if (!current?.id || !messageCursor || loadingOlderMessagesRef.current) return false;
    if (isDemoConversation(current.id)) return false;
    const conversationId = current.id;
    const channelId = current.channel || activeChannel;
    loadingOlderMessagesRef.current = true;
    setLoadingOlderMessages(true);
    try {
      const params = new URLSearchParams({ limit: String(MESSAGE_PAGE_SIZE), cursor: messageCursor });
      const response = await api(`/conversations/${conversationId}/messages?${params.toString()}`);
      if (activeMessageRequestRef.current.conversationId !== conversationId || activeMessageRequestRef.current.channelId !== channelId) return false;
      const older = (response?.items || []).map((m) => toMessage(m, lang));
      setMessageCursor(response?.next_cursor ?? null);
      setConvMap((previous) => ({
        ...previous,
        [channelId]: (previous[channelId] || []).map((row) => {
          if (row.id !== conversationId) return row;
          const existingIds = new Set((row.messages || []).map((message) => message.id));
          return { ...row, messages: [...older.filter((message) => !existingIds.has(message.id)), ...(row.messages || [])] };
        }),
      }));
      return true;
    } catch (e) {
      setMessagesError({ conversationId, channelId, message: errText(e, lang, "تعذر تحميل الرسائل الأقدم.", "Could not load earlier messages.") });
      return false;
    } finally {
      loadingOlderMessagesRef.current = false;
      setLoadingOlderMessages(false);
    }
  }, [activeChannel, current?.id, lang, messageCursor]);

  const channelOfConversation = (conversationId, fallbackRow) =>
    fallbackRow?.channel
    || CHANNELS.map((ch) => ch.id).find((id) => (convMap[id] || []).some((row) => row.id === conversationId))
    || (activeChannel === "all" ? "webchat" : activeChannel);

  function selectConversation(conversation) {
    const rowChannel = channelOfConversation(conversation.id, conversation);
    setActiveId(conversation.id);
    if (conversation.unread <= 0) return;
    if (isDemoConversation(conversation.id)) {
      setConvMap((previous) => {
        const next = {
          ...previous,
          [rowChannel]: (previous[rowChannel] || []).map((row) =>
            row.id === conversation.id ? { ...row, unread: 0 } : row
          ),
        };
        saveDemoInbox(Object.fromEntries(CHANNELS.map((channel) => [
          channel.id,
          (next[channel.id] || []).filter(isDemoConversationRow),
        ])));
        return next;
      });
      return;
    }
    // The customer sees blue ticks only when the business really read their message.
    // A courtesy: a failure is silent and never blocks opening the chat.
    if (supportsReadSignal(conversation) && !conversation.markedUnread) {
      api(`/conversations/${conversation.id}/read-signal`, {
        method: "POST",
        body: readSignalBody(false),
      }).catch(() => {});
    }
    api(`/conversations/${conversation.id}/read`, { method: "POST" })
      .then(() => {
        setConvMap((previous) => ({
          ...previous,
          [rowChannel]: (previous[rowChannel] || []).map((row) =>
            row.id === conversation.id ? { ...row, unread: 0 } : row
          ),
        }));
      })
      .catch((e) => setError(errText(e, lang, "تعذر تعليم المحادثة كمقروءة.", "Could not mark the conversation as read.")));
  }

  // Pin, mute, archive or mark unread. The server answers with the new state;
  // the list changes only after it confirms, never on a guess.
  async function changeListState(conversation, body) {
    if (isDemoConversation(conversation.id)) return;
    try {
      const saved = await api(`/conversations/${conversation.id}/list-state`, { method: "POST", body });
      setConvMap((previous) => ({
        ...previous,
        [channelOfConversation(conversation.id, conversation)]: (previous[channelOfConversation(conversation.id, conversation)] || []).map((row) => row.id === conversation.id ? {
          ...row,
          pinnedAt: saved.pinned_at || null,
          mutedUntil: saved.muted_until || null,
          archivedAt: saved.archived_at || null,
          markedUnread: Boolean(saved.marked_unread),
        } : row),
      }));
    } catch (e) {
      setError(errText(e, lang, "تعذر تحديث المحادثة.", "Could not update the conversation."));
    }
  }

  // Close (resolve) a conversation, or reopen it on the same thread. The
  // server answers with the new status; the row changes only after it
  // confirms. Nothing is sent to the customer either way — closing only
  // stops staff replies here until the conversation is reopened (or the
  // customer writes again, which starts a fresh conversation server-side).
  async function toggleConversationClosed(conversation) {
    if (!conversation?.id || closingIds.has(conversation.id)) return false;
    const reopening = conversation.backendStatus === "closed";
    const apply = (backendStatus) => {
      setConvMap((previous) => ({
        ...previous,
        [channelOfConversation(conversation.id, conversation)]: (previous[channelOfConversation(conversation.id, conversation)] || []).map((row) => row.id === conversation.id ? {
          ...row,
          backendStatus,
          status: backendStatus === "closed" ? "resolved" : "waiting",
          unread: backendStatus === "closed" ? 0 : row.unread,
        } : row),
      }));
    };
    if (isDemoConversation(conversation.id)) {
      apply(reopening ? "open" : "closed");
      return true;
    }
    setClosingIds((previous) => new Set(previous).add(conversation.id));
    setError(null);
    try {
      const saved = await api(`/conversations/${conversation.id}/${reopening ? "reopen" : "close"}`, { method: "POST" });
      apply(saved?.status || (reopening ? "open" : "closed"));
      return true;
    } catch (e) {
      setError(errText(e, lang,
        reopening ? "تعذر إعادة فتح المحادثة. حاول مرة أخرى." : "تعذر إغلاق المحادثة. حاول مرة أخرى.",
        reopening ? "Could not reopen the conversation. Try again." : "Could not close the conversation. Try again."));
      return false;
    } finally {
      setClosingIds((previous) => {
        const next = new Set(previous);
        next.delete(conversation.id);
        return next;
      });
    }
  }

  // Who a conversation can be assigned to. Names only, from the inbox's
  // own roster — the settings roster stays behind settings:read, which
  // staff working this inbox do not hold. A failure never blocks
  // assign-to-me/unassign; the menu says the roster could not load. The
  // roster is channel-scoped (only members who could open THIS chat), so
  // loads are sequenced: switching the open conversation's channel — or
  // opening the menu — reloads it, and a slow answer for the channel just
  // left must not land over the new channel's roster.
  const langRef = useRef(lang);
  langRef.current = lang;
  const assigneesLoaderRef = useRef(null);
  if (!assigneesLoaderRef.current) {
    assigneesLoaderRef.current = createAssigneeLoader(
      (channel) => api(channel ? `/inbox/assignees?channel=${encodeURIComponent(channel)}` : "/inbox/assignees"),
      {
        onRows: (rows) => {
          setAssignees(Array.isArray(rows) ? rows.filter((row) => row?.id && row?.name) : []);
          setAssigneesError("");
        },
        onError: () => {
          setAssigneesError(langRef.current === "ar" ? "تعذر تحميل أعضاء الفريق." : "Could not load team members.");
        },
      },
    );
  }
  const loadAssignees = useCallback(async (channel) => {
    if (demoAccount) {
      assigneesLoaderRef.current.invalidate();
      setAssignees(user?.id ? [{ id: user.id, name: user.full_name || user.name || String(user.email || "").split("@")[0] }] : []);
      setAssigneesError("");
      return;
    }
    await assigneesLoaderRef.current(channel);
  }, [demoAccount, user?.email, user?.full_name, user?.id, user?.name]);

  // The roster follows the open conversation's channel: a roster narrowed
  // for WhatsApp left standing over a Messenger chat hides the assignee's
  // name (she may be locked out of WhatsApp, not Messenger) and offers
  // the wrong members until the menu happens to reload it. The previous
  // roster stays on screen until the new answer lands, so the name does
  // not blink out; the loader's sequence keeps the answers in order.
  useEffect(() => { void loadAssignees(effectiveChannelId); }, [effectiveChannelId, loadAssignees]);

  // Assign, reassign or unassign (userId null) the open conversation. The
  // list and the mine/unassigned counts change only from the server's
  // answer; a refusal keeps the old assignee on screen and says why in
  // the owner's language.
  async function assignConversation(conversation, userId) {
    if (!conversation?.id || assigningIds.has(conversation.id)) return false;
    if (isDemoConversation(conversation.id)) {
      assignmentVersionRef.current.set(
        conversation.id, (assignmentVersionRef.current.get(conversation.id) || 0) + 1,
      );
      setConvMap((previous) => {
        const next = applyAssignmentToMap(previous, conversation.id, userId ?? null);
        saveDemoInbox(Object.fromEntries(CHANNELS.map((channel) => [
          channel.id,
          (next[channel.id] || []).filter(isDemoConversationRow),
        ])));
        return next;
      });
      return true;
    }
    setAssigningIds((previous) => new Set(previous).add(conversation.id));
    setError(null);
    try {
      const assigneeUserId = await requestAssignment(api, conversation.id, userId ?? null);
      // Bump only on the server's confirmation: a poll that left before
      // it carries the old assignee and must not write it back, while a
      // poll that leaves after it reads the new one from the server.
      assignmentVersionRef.current.set(
        conversation.id, (assignmentVersionRef.current.get(conversation.id) || 0) + 1,
      );
      setConvMap((previous) => applyAssignmentToMap(previous, conversation.id, assigneeUserId));
      // Server counts exclude archived chats, so assigning one must not
      // move the local mine/unassigned counts either.
      if (!conversation.archivedAt) {
        setCountsByChannel((previous) => adjustAssignmentCounts(
          previous,
          channelOfConversation(conversation.id, conversation),
          conversation.assigneeUserId || null,
          assigneeUserId,
          user?.id,
        ));
      }
      return true;
    } catch {
      // A fixed sentence in the owner's language — never the server's raw
      // error text, which is an internal message, not copy.
      setError(lang === "ar"
        ? "تعذر إسناد المحادثة. حاول مرة أخرى."
        : "Could not assign the conversation. Try again.");
      return false;
    } finally {
      setAssigningIds((previous) => {
        const next = new Set(previous);
        next.delete(conversation.id);
        return next;
      });
    }
  }

  async function handleSend(conversationId, text, opts = {}) {
    // Read-only preview (unconnected WhatsApp/Telegram demo data):
    // nothing leaves FIHRIST — no server call, no local echo claiming a
    // send happened.
    if (isReadOnlyChannel(channelOfConversation(conversationId))) {
      setError(t("inbox.sendDisabledNotConnected"));
      return false;
    }
    if (isDemoConversation(conversationId)) {
      const createdAt = new Date().toISOString();
      const localMessage = {
        id: `${conversationId}:m${Date.now()}`,
        side: "out",
        text,
        time: displayTime(createdAt, lang),
        createdAt,
        status: "sent",
        senderType: "agent",
      };
      setConvMap((previous) => {
        const next = {
          ...previous,
          [channelOfConversation(conversationId)]: (() => {
            const rows = previous[channelOfConversation(conversationId)] || [];
            const row = rows.find((item) => item.id === conversationId);
            if (!row) return rows;
            const updated = { ...row, preview: text, time: formatListTime(createdAt, lang), createdAt, lastAt: createdAt, lastDirection: "outbound", lastStatus: "sent", lastContentType: "text", unread: 0, markedUnread: false, messages: [...(row.messages || []), localMessage] };
            return [updated, ...rows.filter((item) => item.id !== conversationId)];
          })(),
        };
        saveDemoInbox(Object.fromEntries(CHANNELS.map((channel) => [
          channel.id,
          (next[channel.id] || []).filter(isDemoConversationRow),
        ])));
        return next;
      });
      return true;
    }
    // Captured BEFORE the await: the user may switch channel while the request
    // is in flight, and the local echo must land in the channel it was sent from.
    const channelId = channelOfConversation(conversationId);
    setSendingIds((prev) => new Set(prev).add(conversationId));
    setError(null);
    try {
      const result = await sendReply(conversationId, opts.template || opts.interactive || opts.location || opts.contacts ? "" : text, { replyToId: opts.replyTo?.id || null, mediaId: opts.mediaId || null, heart: Boolean(opts.heart), sharePostId: opts.sharePostId || null, quickReplies: opts.quickReplies || null, templateName: opts.template?.name || null, templateVars: opts.template?.vars || null, templateLanguage: opts.template?.language || null, interactive: opts.interactive || null, location: opts.location || null, contacts: opts.contacts || null });
      if (!result.ok) {
        setError(result.error);
        return false;
      }
      const sent = result.sent;
      const createdAt = sent?.created_at || new Date().toISOString();
      // A file the agent just sent shows from the local copy (the server's link
      // is signed and arrives with the next load), as its own kind of message.
      const sentFile = opts.mediaId
        ? {
            mediaType: opts.mediaKind,
            contentType: { image: "image", sticker: "image", audio: "voice", video: "video", document: "file" }[opts.mediaKind],
            mediaUrl: opts.previewFile ? URL.createObjectURL(opts.previewFile) : undefined,
            fileName: opts.filename,
          }
        : {};
      const localMessage = {
        id: sent?.id || `${conversationId}-${Date.now()}`,
        // No server id yet: this echo cannot be reacted to until the list reloads.
        unsaved: !sent?.id,
        side: "out",
        ...sentFile,
        // The heart is stored like an incoming one (a sticker holding the heart) so it draws the same.
        ...(opts.quickReplies?.length ? { quickReplies: opts.quickReplies } : {}),
        ...(opts.heart ? { contentType: "sticker" } : {}),
        // Buttons / a list / a link show at once, drawn from what was typed; the reload swaps in the server's copy.
        ...(opts.interactive ? { contentType: "interactive", interactive: toDisplay(opts.interactive) } : {}),
        // A shared place / contact card shows at once as the same card the reload returns.
        ...(opts.location ? { contentType: "location", structured: { type: "location", ...opts.location } } : {}),
        ...(opts.contacts ? { contentType: "contact", structured: { type: "contacts", contacts: opts.contacts.map((c) => ({ name: typeof c.name === "string" ? c.name : c.name?.formatted_name, phones: (c.phones || []).map((ph) => (typeof ph === "string" ? ph : ph.phone)) })) } } : {}),
        // A shared post shows at once as the same card an incoming one draws, until the list reloads from the server.
        ...(opts.sharePostId && opts.sharedPost
          ? { contentType: "share", card: { type: "share", kind: "ig_post", url: opts.sharedPost.permalink || null, title: opts.sharedPost.caption || null } }
          : {}),
        text: opts.heart ? "\u2764\ufe0f" : (opts.interactive ? previewLines(opts.interactive) : opts.location ? `📍 ${opts.location.name || opts.location.address || ""}`.trim() : opts.contacts ? opts.contacts.map((c) => `${typeof c.name === "string" ? c.name : c.name?.formatted_name || ""} ${(c.phones?.[0]?.phone || c.phones?.[0] || "")}`).join("\n") : (opts.template?.preview ?? text)),
        time: displayTime(createdAt),
        createdAt,
        status: sent?.status || "queued",
        // The quote is shown straight away, built from the message being answered.
        replyTo: opts.replyTo
          ? {
              id: opts.replyTo.id,
              available: true,
              direction: opts.replyTo.side === "out" ? "outbound" : "inbound",
              content_type: opts.replyTo.contentType || "text",
              body: opts.replyTo.text || "",
            }
          : null,
      };
      setConvMap((previous) => appendLocalMessage(previous, channelId, conversationId, localMessage, opts.heart ? "\u2764\ufe0f" : text || opts.filename || opts.sharedPost?.caption || ""));
      return true;
    } finally {
      setSendingIds((prev) => { const next = new Set(prev); next.delete(conversationId); return next; });
    }
  }

  // Show the reaction at once, then ask the server; if it refuses, put it back
  // and say why, so the screen never claims a reaction that was not sent.
  async function handleReact(conversationId, messageId, emoji, previous = "") {
    const channelId = channelOfConversation(conversationId);
    if (isReadOnlyChannel(channelId)) {
      setError(t("inbox.sendDisabledNotConnected"));
      return false;
    }
    if (demoAccount) {
      setConvMap((prev) => setMyReaction(prev, channelId, conversationId, messageId, emoji, previous));
      return true;
    }
    setConvMap((prev) => setMyReaction(prev, channelId, conversationId, messageId, emoji, previous));
    const result = await sendReaction(conversationId, messageId, emoji);
    if (!result.ok) {
      setConvMap((prev) => setMyReaction(prev, channelId, conversationId, messageId, previous, emoji));
      setError(result.error);
      return false;
    }
    return true;
  }

  // Re-send a message that failed. The row flips to queued at once so the red
  // failure clears while the worker picks it up; if the server refuses (the
  // message is no longer failed, or a retry is already in flight) the failure
  // is put back with the ORIGINAL provider reason, so the screen never claims
  // a retry that did not happen and never overwrites why the send failed
  // with the retry request's own error (that one goes to the banner).
  // On success the messages are re-fetched a few seconds later so a second
  // failure after the retry does not stay invisible behind the optimistic
  // "queued" (polling also covers it, this is just faster).
  async function handleRetryMessage(conversationId, messageId) {
    const channelId = channelOfConversation(conversationId);
    if (isReadOnlyChannel(channelId)) {
      setError(t("inbox.sendDisabledNotConnected"));
      return false;
    }
    if (isDemoConversation(conversationId)) return false;
    const original = (convMap[channelId] || [])
      .find((row) => row.id === conversationId)?.messages
      ?.find((m) => m.id === messageId);
    const originalError = original?.error ?? null;
    const originalStatus = original?.status || "failed";
    setConvMap((previous) => ({
      ...previous,
      [channelId]: (previous[channelId] || []).map((row) =>
        row.id === conversationId
          ? {
              ...row,
              messages: (row.messages || []).map((m) =>
                m.id === messageId ? { ...m, status: "queued", error: null, retrying: true } : m
              ),
            }
          : row
      ),
    }));
    const result = await retryMessage(conversationId, messageId);
    if (!result.ok) {
      setConvMap((previous) => ({
        ...previous,
        [channelId]: (previous[channelId] || []).map((row) =>
          row.id === conversationId
            ? {
                ...row,
                messages: (row.messages || []).map((m) =>
                  m.id === messageId
                    ? { ...m, status: originalStatus, error: originalError, retrying: false }
                    : m
                ),
              }
            : row
        ),
      }));
      setError(result.error);
      return false;
    }
    setConvMap((previous) => ({
      ...previous,
      [channelId]: (previous[channelId] || []).map((row) =>
        row.id === conversationId
          ? {
              ...row,
              messages: (row.messages || []).map((m) =>
                m.id === messageId
                  ? { ...m, status: result.message?.status || "queued", error: null, retrying: false }
                  : m
              ),
            }
          : row
      ),
    }));
    window.setTimeout(() => setMessageRetryAttempt((attempt) => attempt + 1), 3000);
    return true;
  }

  async function decideApproval(approval, decision) {
    if (!approval) return false;
    setPendingDecision(true);
    setError(null);
    try {
      await api(`/ai/approvals/${approval.id}/decide`, {
        method: "POST",
        body: { decision },
      });
      setApprovals((previous) => previous.filter((item) => item.id !== approval.id));
      await Promise.all([reloadApprovals(), reloadInbox()]);
      return true;
    } catch (e) {
      setError(errText(e, lang, "تعذر تسجيل قرار الموافقة.", "Could not record the approval decision."));
      return false;
    } finally {
      setPendingDecision(false);
    }
  }

  function addInstagramPageReply(commentId, postId, text) {
    if (!demoAccount) return;
    setInstagramPosts((previous) => {
      const createdAt = new Date();
      const reply = {
        id: `demo:instagram-reply:${createdAt.getTime()}`,
        author: "fihrist.store",
        handle: "fihrist.store",
        avatarUrl: "/fihrist-mark.svg",
        timeLabel: lang === "ar" ? "الآن" : "Just now",
        text,
        likes: 0,
        isPage: true,
        isAgent: false,
        replies: [],
      };
      const updated = previous.map((post) => {
        if (post.id !== postId) return post;
        if (!commentId) return { ...post, comments: [...(post.comments || []), { ...reply, id: `demo:instagram-comment:${createdAt.getTime()}` }] };
        const addReply = (comments) => (comments || []).map((comment) => {
          if (comment.id === commentId) return { ...comment, replies: [...(comment.replies || []), reply] };
          return comment.replies?.some((nested) => nested.id === commentId)
            ? { ...comment, replies: addReply(comment.replies) }
            : comment;
        });
        return { ...post, comments: addReply(post.comments) };
      });
      saveDemoInstagramPosts(updated);
      return updated;
    });
  }

  // Memoized (B-24): a parent re-render must not re-render list+chat.
  const value = useMemo(() => ({
    t,
    lang,
    user,
    demoAccount,
    activeChannel,
    setActiveChannel,
    instagramPosts,
    instagramMode,
    setInstagramMode,
    chatListWidth,
    isResizingChatList,
    messengerThemes,
    setMessengerThemes,
    mobileChatOpen,
    setMobileChatOpen,
    activeId,
    setActiveId,
    instagramFolder,
    setInstagramFolder,
    filter,
    setFilter,
    query,
    setQuery,
    telegramListScrolling,
    setTelegramListScrolling,
    convMap,
    channelStatus,
    channelStatusFailed,
    approvals,
    approvalLoadError,
    setApprovalLoadError,
    loadingInbox,
    inboxLoadError,
    inboxMoreError,
    inboxCursor,
    loadingMoreInbox,
    setInboxRetryAttempt,
    loadingMessages,
    loadingOlderMessages,
    messageCursor,
    messagesError,
    setMessageRetryAttempt,
    sending: current ? sendingIds.has(current.id) : false,
    sendingIds,
    assignees,
    assigneesError,
    loadAssignees,
    assignConversation,
    assigning: current ? assigningIds.has(current.id) : false,
    countsByChannel,
    pendingApprovalCount,
    pendingDecision,
    error,
    setError,
    inboxSplitRef,
    telegramListScrollTimerRef,
    handleResizePointerDown,
    handleResizePointerMove,
    finishChatListResize,
    handleResizeKeyDown,
    loadMoreConversations,
    reloadApprovals,
    reloadInbox,
    channels,
    channel: effectiveChannel,
    isAllChannels,
    isWhatsApp,
    isTelegram,
    isInstagram,
    isMessenger,
    isFacebook,
    igLive,
    conversations,
    FILTERS,
    filtered,
    instagramFolders,
    visibleConversations,
    current,
    pendingApproval,
    connectedCount,
    activeChannelReadOnly,
    hideConnectionNotices,
    unreadByChannel,
    instagramAccountIdentity,
    loadOlderMessages,
    selectConversation,
    changeListState,
    toggleConversationClosed,
    closingIds,
    handleSend,
    handleReact,
    handleRetryMessage,
    decideApproval,
    addInstagramPageReply,
  }), [t, lang, user, demoAccount, activeChannel, setActiveChannel, instagramPosts, instagramMode, setInstagramMode, chatListWidth, isResizingChatList, messengerThemes, setMessengerThemes, mobileChatOpen, setMobileChatOpen, activeId, setActiveId, instagramFolder, setInstagramFolder, filter, setFilter, query, setQuery, telegramListScrolling, setTelegramListScrolling, convMap, channelStatus, channelStatusFailed, approvals, approvalLoadError, setApprovalLoadError, loadingInbox, inboxLoadError, inboxMoreError, inboxCursor, loadingMoreInbox, setInboxRetryAttempt, loadingMessages, loadingOlderMessages, messageCursor, messagesError, setMessageRetryAttempt, sendingIds, assignees, assigneesError, loadAssignees, assigningIds, countsByChannel, pendingApprovalCount, pendingDecision, error, setError, inboxSplitRef, telegramListScrollTimerRef, handleResizePointerDown, handleResizePointerMove, finishChatListResize, handleResizeKeyDown, loadMoreConversations, reloadApprovals, reloadInbox, channels, effectiveChannel, isAllChannels, isWhatsApp, isTelegram, isInstagram, isMessenger, isFacebook, igLive, conversations, FILTERS, filtered, instagramFolders, visibleConversations, current, pendingApproval, connectedCount, activeChannelReadOnly, hideConnectionNotices, unreadByChannel, instagramAccountIdentity, loadOlderMessages, selectConversation, changeListState, toggleConversationClosed, closingIds, handleSend, handleReact, handleRetryMessage, decideApproval, addInstagramPageReply]);
  return <InboxContext.Provider value={value}>{children}</InboxContext.Provider>;
}
