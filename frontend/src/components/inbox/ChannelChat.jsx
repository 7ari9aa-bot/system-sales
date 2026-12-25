import React, { Suspense, lazy, useState, useRef, useEffect, useLayoutEffect, useCallback } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Search,
  MessagesSquare,
  Sparkles,
  X,
  Check,
  CheckCheck,
  Paperclip,
  ImageIcon,
  Mic,
  Smile,
  Heart,
  MoreVertical,
  Send,
  Palette,
  Play,
  Pause,
  ThumbsUp,
  Reply,
  Copy,
  Star,
  Download,
  Briefcase,
  NotebookPen,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { isSafeMediaLink, safeMediaUrl } from "@/lib/safeMediaUrl";
import { approvalActionSentence, approvalPayloadLines } from "@/lib/approvalPayload";
import ConversationAvatar from "@/components/inbox/ConversationAvatar";
import AssignmentMenu from "@/components/inbox/AssignmentMenu";
import ConversationNotesPanel from "@/components/inbox/ConversationNotesPanel";
import { InboxToolsRow } from "@/components/inbox/InboxTools";
import { assigneeLabel } from "@/lib/inboxAssignment";
import { MESSENGER_CHAT_THEMES } from "@/lib/channels";

// The six emoji Messenger's reaction picker offers, in its order. The Send API refuses any other,
// so the picker offers exactly these.
const MESSENGER_REACTIONS = ["👍", "❤️", "😂", "😮", "😢", "😡"];
import { messengerBubbleBackground, messengerBubbleCorners, messengerClockTime, messengerGroup, messengerLinkHost, messengerLinkParts, messengerMessageShape, messengerQuoteText, messengerReactionSummary, messengerSeenMessageId, messengerStatusLine, messengerTimeDivider } from "./messengerChat";
import ChannelContactDrawer from "@/components/inbox/ChannelContactDrawer";
const ChannelEmojiStickerPicker = lazy(() => import("@/components/inbox/ChannelEmojiStickerPicker"));
import ChannelAttachmentMenu from "@/components/inbox/ChannelAttachmentMenu";
import ContextMenuPortal from "@/components/inbox/ContextMenuPortal";
import IgQuickReplies, { quickReplyProblem } from "@/components/inbox/instagram/IgQuickReplies";
const CustomerDrawer = lazy(() => import("@/components/customers/CustomerDrawer"));
const ImageViewer = lazy(() => import("./whatsapp/ImageViewer"));
import { galleryOf } from "./whatsapp/mediaGallery";
import WhatsAppBubble, { WHATSAPP_FONT } from "./whatsapp/WhatsAppBubble";
import MessageSource from "./whatsapp/MessageSource";
import CoexistenceBanner from "./whatsapp/CoexistenceBanner";
import ContactInfoPanel from "./whatsapp/ContactInfoPanel";
import ChatHeader from "./whatsapp/ChatHeader";
import Composer from "./whatsapp/Composer";
const TemplatePicker = lazy(() => import("./whatsapp/TemplatePicker"));
const InteractiveComposer = lazy(() => import("./whatsapp/InteractiveComposer"));
const ShareContactDialog = lazy(() => import("./whatsapp/ShareDialogs").then((m) => ({ default: m.ShareContactDialog })));
const ShareLocationDialog = lazy(() => import("./whatsapp/ShareDialogs").then((m) => ({ default: m.ShareLocationDialog })));
import { composerAvailability } from "./whatsapp/composerState";
import AttachPreview from "./whatsapp/AttachPreview";
import VoiceRecorder from "./whatsapp/VoiceRecorder";
import MessengerVoiceRecorder from "./MessengerVoiceRecorder";
import { checkFile } from "./whatsapp/attachments";
import { ACCEPT as IG_ACCEPT, checkFile as checkInstagramFile } from "./instagram/igAttachments";
import IgAttachPreview from "./instagram/IgAttachPreview";
import ChannelAttachPreview from "./ChannelAttachPreview";
import { checkFile as checkChannelFile, mimeOf as mimeOfChannelFile } from "./channelAttachments";
import { checkWebchatFile, mimeOfWebchatFile } from "./webchatAttachments";
import { uploadMedia } from "@/lib/inboxSend";
import { CallBody, ChoiceBody, ContactBody, DocumentBody, InteractiveBody, LocationBody, OrderBody, PhotoBody, StickerBody, UnsupportedBody, VideoBody } from "./whatsapp/MessageBodies";
import { InstagramBubble } from "./instagram/InstagramBubble";
import { friendlySendError } from "@/pages/settings/channels/channelHelpers";
import { instagramQuoteText } from "./instagram/messageKind";
import { instagramGroup } from "./instagram/igGroup";
import IgAvatar from "@/components/instagram/IgAvatar";
import { IgBack, IgInfo, IgVerified } from "@/components/instagram/igIcons";
import { displayBody, looksLikeFileName, messageKind } from "./whatsapp/messageKind";
import { api } from "@/lib/api";
import { readSignalBody, shouldSignalTyping, supportsReadSignal } from "./whatsapp/readSignal";
import { formatCurrency } from "@/lib/regional";
import { isAwayFromBottom, unreadSince } from "./whatsapp/scrollState";
import { ChevronDownIcon } from "./whatsapp/icons";
import MessageStatus from "./whatsapp/MessageStatus";

/**
 * Close (resolve) this conversation, or reopen it. FIHRIST's own action, so
 * it sits with assignment/notes — never inside a platform's own header.
 * Closing asks first: it stops staff replies on the thread until reopened.
 * Nothing is sent to the customer either way.
 */
export function CloseConversationButton({ conversation, lang = "ar", busy = false, onToggle }) {
  const closed = conversation?.backendStatus === "closed";
  const isAr = lang === "ar";
  return (
    <button
      type="button"
      data-testid="conversation-close-toggle"
      data-action={closed ? "reopen" : "close"}
      disabled={busy}
      title={
        closed
          ? isAr
            ? "إعادة فتح المحادثة للرد عليها من جديد"
            : "Reopen this conversation to reply on it again"
          : isAr
            ? "إغلاق المحادثة باعتبارها منتهية — مش هيتبعت حاجة للعميل"
            : "Close this conversation as resolved — nothing is sent to the customer"
      }
      onClick={() => {
        if (
          !closed &&
          !window.confirm(
            isAr
              ? "إغلاق المحادثة دي باعتبارها منتهية؟ مش هتقدر تبعت عليها لحد ما تعيد فتحها، ومش هيتبعت أي حاجة للعميل."
              : "Close this conversation as resolved? You will not be able to reply on it until you reopen it, and nothing is sent to the customer.",
          )
        ) {
          return;
        }
        void onToggle?.(conversation);
      }}
      className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {closed ? (isAr ? "إعادة فتح المحادثة" : "Reopen conversation") : isAr ? "إغلاق المحادثة" : "Close conversation"}
    </button>
  );
}

export default function ChannelChat({
  channel,
  className = "",
  onBack,
  messengerThemeId,
  onMessengerThemeChange,
  lang = "en",
  conversation,
  approval,
  approvalCount = 0,
  loadingMessages = false,
  loadingOlderMessages = false,
  hasOlderMessages = false,
  onLoadOlderMessages,
  messagesError = "",
  onRetryMessages,
  sending = false,
  // Non-empty when the channel is a read-only preview (unconnected,
  // demo data): the composer is replaced by this notice, so no send
  // surface — text, media, templates, voice — is reachable at all.
  readOnlyReason = "",
  hideConnectionNotices = false,
  sendError = "",
  onDismissSendError,
  pendingDecision = false,
  t,
  onSend,
  onReact,
  onRetryMessage,
  onListStateChange,
  onToggleConversationClosed,
  conversationStatusBusy = false,
  assignees = [],
  assigneesError = "",
  currentUserId = null,
  assigning = false,
  onAssign,
  onLoadAssignees,
  pinnedCount = 0,
  onApprove,
  onDecline,
  onViewProfile,
  headerAction = null,
  emptyStateText = "",
}) {
  const [text, setText] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  // FIHRIST business tools are not part of any platform surface: on
  // Instagram they stay off the main surface behind one honest toggle;
  // elsewhere the strip is one slim row. Functions stay fully wired.
  const [bizToolsOpen, setBizToolsOpen] = useState(null);
  const showBizTools = bizToolsOpen ?? channel?.id !== "instagram";
  const [searchQuery, setSearchQuery] = useState("");
  const [themePickerOpen, setThemePickerOpen] = useState(false);
  const [telegramMessagesScrolling, setTelegramMessagesScrolling] = useState(false);

  // Authentic Channel states
  const [contactDrawerOpen, setContactDrawerOpen] = useState(false);
  const [emojiPickerOpen, setEmojiPickerOpen] = useState(false);
  const [attachmentMenuOpen, setAttachmentMenuOpen] = useState(false);
  const [igAttachMenuOpen, setIgAttachMenuOpen] = useState(false);
  const messengerImageInput = useRef(null);
  const messengerGifInput = useRef(null);
  const igFileInput = useRef(null);
  const [quickOpen, setQuickOpen] = useState(false);
  const [pollOpen, setPollOpen] = useState(false);
  const [pollQuestion, setPollQuestion] = useState("");
  const [pollOptions, setPollOptions] = useState("");
  const [quickReplies, setQuickReplies] = useState([]);
  const [isRecordingVoice, setIsRecordingVoice] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [interactiveOpen, setInteractiveOpen] = useState(false);
  const [shareLocationOpen, setShareLocationOpen] = useState(false);
  const [shareContactOpen, setShareContactOpen] = useState(false);
  // A send refusal belongs to the surface that sent it. Opening a send dialog
  // drops any earlier refusal (e.g. a typed-text failure) so it never reads as
  // a template/interactive failure inside the dialog, and closing the dialog
  // drops its own refusal so the chat strip does not resurrect it as a stale
  // text error once the dialog is gone.
  const openTemplates = () => { onDismissSendError?.(); setTemplatesOpen(true); };
  const closeTemplates = () => { onDismissSendError?.(); setTemplatesOpen(false); };
  const openInteractive = () => { onDismissSendError?.(); setInteractiveOpen(true); };
  const closeInteractive = () => { onDismissSendError?.(); setInteractiveOpen(false); };
  const openShareLocation = () => { onDismissSendError?.(); setShareLocationOpen(true); };
  const closeShareLocation = () => { onDismissSendError?.(); setShareLocationOpen(false); };
  const openShareContact = () => { onDismissSendError?.(); setShareContactOpen(true); };
  const closeShareContact = () => { onDismissSendError?.(); setShareContactOpen(false); };
  // WhatsApp only: the file the agent picked (or the voice note just recorded),
  // shown in a preview until Send uploads it and sends the message.
  const [attachment, setAttachment] = useState(null); // { file, kind, asSticker, audioUrl? }
  const [uploading, setUploading] = useState(false);
  const [attachError, setAttachError] = useState("");
  const [customer360Record, setCustomer360Record] = useState(null);
  const [waCustomer, setWaCustomer] = useState(null);
  const [actionError, setActionError] = useState("");
  const [feedbackNotice, setFeedbackNotice] = useState("");
  // CUSTOMER_FEEDBACK: built in MessengerDetails, but buried in the drawer —
  // the live tester never found it. The tools row carries it visibly too.
  async function requestMessengerFeedback() {
    if (!conversation?.id) return;
    setFeedbackNotice("");
    try {
      await api(`/conversations/${conversation.id}/messenger/feedback`, { method: "POST", body: {} });
      setFeedbackNotice(lang === "ar" ? "اتبعث طلب التقييم — رد العميل هيظهر في المحادثة" : "Feedback request sent — the rating will appear in the thread");
    } catch (e) {
      setFeedbackNotice(e?.message || (lang === "ar" ? "تعذر إرسال طلب التقييم" : "Could not send the feedback request"));
    }
  }

  // Website chat: visitor typing/blocked presence, CSAT request, block.
  const isWebchatChannel = channel.id === "webchat";
  const [webchatPresence, setWebchatPresence] = useState({ visitor_typing: false, blocked: false });
  const [webchatNotice, setWebchatNotice] = useState("");
  useEffect(() => {
    setWebchatPresence({ visitor_typing: false, blocked: false });
    setWebchatNotice("");
    if (!isWebchatChannel || !conversation?.id) return undefined;
    let alive = true;
    const load = () => api(`/conversations/${conversation.id}/webchat-presence`)
      .then((row) => { if (alive && row) setWebchatPresence(row); })
      .catch(() => {});
    load();
    const timer = window.setInterval(load, 4000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [isWebchatChannel, conversation?.id]);
  async function requestWebchatCsat() {
    if (!conversation?.id) return;
    setWebchatNotice("");
    try {
      await api(`/conversations/${conversation.id}/webchat-csat-request`, { method: "POST", body: {} });
      setWebchatNotice(lang === "ar" ? "اتبعث طلب التقييم — نجوم التقييم هتظهر للزائر في الويدجت" : "Rating request sent — the stars will show in the widget");
    } catch (e) {
      setWebchatNotice(e?.message || (lang === "ar" ? "تعذر إرسال طلب التقييم" : "Could not send the rating request"));
    }
  }
  async function toggleWebchatBlock() {
    if (!conversation?.id) return;
    const blocked = !webchatPresence.blocked;
    const question = blocked
      ? (lang === "ar" ? "حظر هذا الزائر من محادثة الموقع؟" : "Block this visitor from website chat?")
      : (lang === "ar" ? "فك حظر هذا الزائر؟" : "Unblock this visitor?");
    if (!window.confirm(question)) return;
    setWebchatNotice("");
    try {
      const row = await api(`/conversations/${conversation.id}/webchat-block`, { method: "POST", body: { blocked } });
      setWebchatPresence((prev) => ({ ...prev, blocked: Boolean(row?.blocked) }));
      setWebchatNotice(blocked
        ? (lang === "ar" ? "الزائر اتحظر — مش هيقدر يبعت رسائل جديدة" : "Visitor blocked — they cannot send new messages")
        : (lang === "ar" ? "اتشال الحظر عن الزائر" : "Visitor unblocked"));
    } catch (e) {
      setWebchatNotice(e?.message || (lang === "ar" ? "تعذر تعديل الحظر" : "Could not update the block"));
    }
  }

  // One failed message's Retry button, wherever the row is drawn: the server
  // only re-queues from `failed`, so a second press while one is in flight is
  // refused instead of sending twice.
  const handleRetryFailed = (msg) => {
    if (onRetryMessage && conversation?.id) void onRetryMessage(conversation.id, msg.id);
  };

  // The real customer record (email, spend, purchase block) is read only while
  // the WhatsApp contact panel is open, and never trusted past this chat.
  const waCustomerId = conversation?.customerId || null;
  useEffect(() => {
    setWaCustomer(null);
    if (!contactDrawerOpen || channel.id !== "whatsapp" || !waCustomerId) return undefined;
    let alive = true;
    api(`/customers/${waCustomerId}`).then((row) => { if (alive) setWaCustomer(row); }).catch(() => { if (alive) setWaCustomer(null); });
    return () => { alive = false; };
  }, [contactDrawerOpen, channel.id, waCustomerId]);

  // Meta's block list for this customer, read only while the panel is open.
  // A failed read leaves the rows enabled and the server as the judge.
  const [waBlockState, setWaBlockState] = useState(null);
  useEffect(() => {
    setWaBlockState(null);
    if (!contactDrawerOpen || channel.id !== "whatsapp" || !conversation?.id) return undefined;
    let alive = true;
    api(`/conversations/${conversation.id}/block-state`)
      .then((row) => { if (alive) setWaBlockState(row); })
      .catch(() => { if (alive) setWaBlockState(null); });
    return () => { alive = false; };
  }, [contactDrawerOpen, channel.id, conversation?.id]);

  async function handleWaBlock(action, { report = false, alsoBlock = false } = {}) {
    try {
      const result = await api(`/conversations/${conversation.id}/block`, {
        method: "POST",
        body: { action, report, also_block: alsoBlock },
      });
      if (result && typeof result.blocked === "boolean") {
        setWaBlockState((previous) => ({ ...(previous || {}), blocked: result.blocked }));
      }
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e?.message || (lang === "ar" ? "تعذر تنفيذ الإجراء على واتساب." : "WhatsApp refused that action.") };
    }
  }

  async function toggleBuyBlock(block) {
    if (!waCustomerId) return;
    // A purchase block only: messages keep flowing, and the confirm says so.
    const question = block
      ? (lang === "ar" ? "منع هذا العميل من الشراء؟ لا يؤثر ذلك على الرسائل." : "Block purchases for this customer? Messages are not affected.")
      : (lang === "ar" ? "السماح لهذا العميل بالشراء مجددًا؟" : "Allow purchases for this customer again?");
    if (!window.confirm(question)) return;
    setActionError("");
    try {
      const saved = await api(`/customers/${waCustomerId}/${block ? "block" : "unblock"}`, { method: "POST" });
      setWaCustomer((previous) => (previous ? { ...previous, is_blocked: Boolean(saved?.is_blocked) } : previous));
    } catch (e) {
      // Never silent (B-16): the panel keeps the real state AND says why.
      setActionError(e?.message || (lang === "ar" ? "تعذر تعديل حالة الحظر." : "Could not update the block state."));
    }
  }

  const scrollRef = useRef(null);
  const [awayFromBottom, setAwayFromBottom] = useState(false);
  const [replyingTo, setReplyingTo] = useState(null);
  const [viewerId, setViewerId] = useState(null);
  const [lastSeenId, setLastSeenId] = useState(null);
  const telegramScrollTimerRef = useRef(null);
  const preserveScrollRef = useRef(null);
  const messageViewportRef = useRef({ conversationId: null, latestMessageId: null });

  const isApp = channel.theme === "app";
  const isWhatsApp = channel.id === "whatsapp";
  const isInstagram = channel.id === "instagram";

  // "typing…" on the customer's phone while an agent writes a WhatsApp, Instagram or Messenger reply. One
  // signal per 20s (Meta clears it after 25s), only inside the 24h window, and only
  // while there is text: it is a courtesy, so a failure is silent.
  const typingSentAtRef = useRef(null);
  useEffect(() => {
    if (!(isWhatsApp || isInstagram || isMessenger) || !supportsReadSignal(conversation)) return;
    if (!shouldSignalTyping({ text, lastSentAt: typingSentAtRef.current, lastCustomerMessageAt: conversation.lastCustomerMessageAt, channel: conversation.channel || conversation.channelId })) return;
    typingSentAtRef.current = Date.now();
    api(`/conversations/${conversation.id}/read-signal`, { method: "POST", body: readSignalBody(true) }).catch(() => {});
  }, [text, isWhatsApp, isInstagram, conversation?.id, conversation?.lastCustomerMessageAt]);
  // A different chat starts its own 20s clock.
  useEffect(() => { typingSentAtRef.current = null; setNotesOpen(false); }, [conversation?.id]);
  // Cleared the box after signalling typing: tell Messenger/Instagram to drop
  // the indicator now instead of leaving it on the customer's phone.
  useEffect(() => {
    if (text.trim() || !typingSentAtRef.current) return;
    if (!(isInstagram || channel.id === "messenger") || !conversation?.id) return;
    typingSentAtRef.current = null;
    api(`/conversations/${conversation.id}/read-signal`, { method: "POST", body: readSignalBody(false, true) }).catch(() => {});
  }, [text, isInstagram, channel.id, conversation?.id]);
  const isMessenger = channel.id === "messenger";
  const isWebchat = channel.id === "webchat";
  // Staff typing reaches the visitor's widget (real presence, 8s TTL server-side).
  const webchatTypingAtRef = useRef(0);
  useEffect(() => {
    if (!isWebchat || !conversation?.id) return;
    if (!text.trim()) {
      if (webchatTypingAtRef.current) {
        webchatTypingAtRef.current = 0;
        api(`/conversations/${conversation.id}/webchat-typing`, { method: "POST", body: { typing: false } }).catch(() => {});
      }
      return;
    }
    if (Date.now() - webchatTypingAtRef.current < 4000) return;
    webchatTypingAtRef.current = Date.now();
    api(`/conversations/${conversation.id}/webchat-typing`, { method: "POST", body: { typing: true } }).catch(() => {});
  }, [text, isWebchat, conversation?.id]);
  const isTelegram = channel.id === "telegram";
  const messengerTheme = MESSENGER_CHAT_THEMES.find((theme) => theme.id === messengerThemeId) || MESSENGER_CHAT_THEMES[0];
  const th = isApp ? null : isMessenger ? { ...channel.theme, out: messengerTheme.accent } : channel.theme;
  const allMessages = conversation?.messages || [];

  const messageBackgroundStyle = isWhatsApp ? {
    // Our own doodle tile (light or dark by theme) on WhatsApp's wallpaper
    // colour: nothing is fetched from Meta.
    backgroundColor: "var(--wa-bg-chat)",
    backgroundImage: "var(--wa-wallpaper)",
    backgroundRepeat: "repeat",
    backgroundSize: "320px 352px",
  } : isTelegram ? {
    backgroundColor: "var(--tg-bg)",
    backgroundImage: "url('/telegram-chat-wallpaper.png')",
    backgroundPosition: "center",
    backgroundRepeat: "no-repeat",
    backgroundSize: "cover",
  } : undefined;

  const searchNeedle = searchQuery.trim().toLocaleLowerCase();
  const visibleMessages = searchNeedle
    ? allMessages.filter((message) => String(message.text || "").toLocaleLowerCase().includes(searchNeedle))
    : allMessages;
  // Instagram marks only the newest message WE sent as "Seen"; a search never changes which one it is.
  const lastSentId = (() => {
    for (let i = allMessages.length - 1; i >= 0; i -= 1) {
      if (allMessages[i].side === "out" && allMessages[i].senderType !== "system") return allMessages[i].id;
    }
    return null;
  })();

  // Messenger's only receipt is the reader's avatar under the last bubble they opened, and its
  // header says "Active now" while the customer is writing. Both are derived, never guessed.
  const messengerSeenId = isMessenger ? messengerSeenMessageId(allMessages) : null;
  const messengerStatus = isMessenger ? messengerStatusLine(allMessages, lang) : null;

  useLayoutEffect(() => {
    const element = scrollRef.current;
    if (!element || !conversation) return;
    const messages = conversation.messages || [];
    const latestMessageId = messages.at(-1)?.id ?? null;
    const previous = messageViewportRef.current;
    const preserve = preserveScrollRef.current;

    if (preserve?.conversationId === conversation.id) {
      element.scrollTop = preserve.scrollTop + element.scrollHeight - preserve.scrollHeight;
      preserveScrollRef.current = null;
    } else if (previous.conversationId !== conversation.id) {
      element.scrollTop = element.scrollHeight;
      setLastSeenId(null);
    } else if (previous.latestMessageId !== latestMessageId) {
      const newest = messages.at(-1);
      // WhatsApp never yanks you away from history you are reading: a customer
      // message that arrives while you are scrolled up waits behind the button.
      if (isWhatsApp && newest?.side === "in" && isAwayFromBottom(element)) {
        setLastSeenId((seen) => seen ?? previous.latestMessageId);
      } else {
        element.scrollTop = element.scrollHeight;
      }
    }
    messageViewportRef.current = { conversationId: conversation.id, latestMessageId };
  }, [conversation?.id, conversation?.messages]);

  // B-10: drafts survive switching chats (text, reply target, IG quick
  // replies are kept per conversation; quick replies used to leak INTO the
  // next customer's composer).
  const draftsRef = useRef(new Map());
  const draftValuesRef = useRef({ text: "", replyingTo: null, quickReplies: [] });
  const draftOwnerRef = useRef(null);
  useEffect(() => {
    // Runs BEFORE the values-sync effect below on a switch, so
    // draftValuesRef still holds the previous chat's composer state.
    const previousId = draftOwnerRef.current;
    if (previousId && previousId !== conversation?.id) {
      draftsRef.current.set(previousId, { ...draftValuesRef.current });
    }
    draftOwnerRef.current = conversation?.id || null;
    const draft = conversation?.id ? draftsRef.current.get(conversation.id) : null;
    setText(draft?.text || "");
    setReplyingTo(draft?.replyingTo || null);
    setQuickReplies(draft?.quickReplies || []);
    setQuickOpen(false);
    setViewerId(null);
    setSearchQuery("");
    setSearchOpen(false);
    setThemePickerOpen(false);
    setContactDrawerOpen(false);
    setEmojiPickerOpen(false);
    setAttachmentMenuOpen(false);
    setIgAttachMenuOpen(false);
    setIsRecordingVoice(false);
    setAttachment(null);
    setUploading(false);
    setAttachError("");
  }, [conversation?.id]);
  useEffect(() => {
    draftValuesRef.current = { text, replyingTo, quickReplies };
  });

  useEffect(() => () => clearTimeout(telegramScrollTimerRef.current), []);

  async function submitMessage(overrideBody) {
    const body = String(overrideBody ?? text).trim();
    if (!body || sending || !conversation) return;
    const buttons = (isInstagram || channel.id === "messenger" || channel.id === "telegram") ? quickReplies.map((t) => t.trim()).filter(Boolean) : [];
    if ((isInstagram || channel.id === "messenger" || channel.id === "telegram") && quickReplies.length && quickReplyProblem(quickReplies, lang)) return;
    const opts = { ...(replyingTo ? { replyTo: replyingTo } : {}), ...(buttons.length ? { quickReplies: buttons } : {}) };
    const sent = await onSend?.(conversation.id, body, Object.keys(opts).length ? opts : undefined);
    if (sent !== false) {
      setQuickReplies([]);
      setQuickOpen(false);
      setText("");
      setReplyingTo(null);
      setEmojiPickerOpen(false);
      setAttachmentMenuOpen(false);
      setIgAttachMenuOpen(false);
    }
  }

  // A file was picked: check it here so a wrong one is refused before any upload.
  function pickFile(file, { asSticker = false } = {}) {
    const checked = isInstagram ? checkInstagramFile(file, { lang })
      : isMessenger || isTelegram ? checkChannelFile(file, { channel: channel.id, lang })
      : isWebchat ? checkWebchatFile(file, { lang })
      : checkFile(file, { lang, asSticker });
    if (!checked.ok) { setAttachError(checked.error); return; }
    setAttachError("");
    setAttachment({ file, kind: checked.kind, asSticker });
  }

  async function sendAttachment(caption) {
    if (!attachment || uploading || !conversation) return;
    setUploading(true);
    setAttachError("");
    // An Instagram file carries no caption in the Send API, so the caption goes out as its own
    // message right after the file, the way Instagram's own preview posts it.
    const captionText = isInstagram ? String(caption || "").trim() : String(caption || "");
    const up = await uploadMedia(conversation.id, attachment.file, { asSticker: attachment.asSticker, mimeOf: isMessenger || isTelegram ? mimeOfChannelFile : isWebchat ? mimeOfWebchatFile : null });
    if (!up.ok) { setUploading(false); setAttachError(up.error); return; }
    const sent = await onSend?.(conversation.id, isInstagram ? "" : caption, {
      mediaId: up.media.media_id,
      mediaKind: up.media.kind,
      filename: up.media.filename,
      previewFile: attachment.file,
      replyTo: replyingTo || undefined,
    });
    if (sent !== false && isInstagram && captionText) await onSend?.(conversation.id, captionText);
    setUploading(false);
    if (sent === false) { setAttachError(lang === "ar" ? "تم رفع الملف لكن تعذّر إرساله. حاول مرة أخرى." : "The file was uploaded but could not be sent. Try again."); return; }
    setAttachment(null);
    setReplyingTo(null);
  }

  const loadOlderAtTop = useCallback(async (element) => {
    if (!element || element.scrollTop > 48 || !hasOlderMessages || loadingMessages || loadingOlderMessages) return;
    preserveScrollRef.current = {
      conversationId: conversation.id,
      scrollHeight: element.scrollHeight,
      scrollTop: element.scrollTop,
    };
    const loaded = await onLoadOlderMessages?.();
    if (!loaded) preserveScrollRef.current = null;
  }, [conversation?.id, hasOlderMessages, loadingMessages, loadingOlderMessages, onLoadOlderMessages]);

  const handleMessagesScroll = useCallback((event) => {
    if (isTelegram) {
      setTelegramMessagesScrolling(true);
      clearTimeout(telegramScrollTimerRef.current);
      telegramScrollTimerRef.current = setTimeout(() => setTelegramMessagesScrolling(false), 800);
    }
    void loadOlderAtTop(event.currentTarget);
    const away = isAwayFromBottom(event.currentTarget);
    setAwayFromBottom(away);
    if (!away) setLastSeenId(null);
  }, [isTelegram, loadOlderAtTop]);

  if (!conversation) {
    return (
      <div className={cn("flex-1 grid place-items-center border bg-card text-center p-8", isWhatsApp ? "rounded-xl border-[color:var(--wa-divider)] lg:rounded-none lg:border-y-0 lg:border-r-0 lg:border-l-0" : isInstagram ? "rounded-none border-0 bg-[var(--ig-bg)]" : "rounded-2xl border-border", className, "lg:items-center lg:justify-center")}>
        <div>
          <div className="h-12 w-12 rounded-full bg-surface grid place-items-center mx-auto mb-3">
            <MessagesSquare aria-hidden="true" data-testid="chat-empty-icon" className="h-5 w-5 text-muted-foreground" />
          </div>
          <p data-testid="chat-empty-text" className="text-[13.5px] text-muted-foreground">{emptyStateText || t("inbox.selectConversation")}</p>
        </div>
      </div>
    );
  }

  return (
    <div
      className={cn("relative flex-1 flex flex-col min-h-0 overflow-hidden border", isWhatsApp ? cn("wa-scope rounded-xl border-[color:var(--wa-divider)] lg:rounded-none lg:border-y-0 lg:border-r-0 lg:border-l-0", contactDrawerOpen && "lg:pr-[340px]") : isInstagram ? cn("rounded-none border-0 border-s border-[var(--ig-separator)] bg-[var(--ig-bg)]", contactDrawerOpen && "lg:pr-[340px]") : isMessenger ? "rounded-none border-0 border-s border-[var(--ms-divider)] bg-[var(--ms-bg)]" : "rounded-2xl border-border", className)}
      style={isApp ? undefined : { background: th.chatBg }}
    >
      {isWhatsApp ? (
        <ChatHeader
          conversation={conversation}
          lang={lang}
          pinnedCount={pinnedCount}
          searchOpen={searchOpen}
          AvatarComponent={ConversationAvatar}
          onBack={onBack}
          onOpenInfo={() => setContactDrawerOpen(true)}
          onToggleSearch={() => { setSearchOpen((open) => !open); setSearchQuery(""); }}
          onChange={(body) => onListStateChange?.(conversation, body)}
        />
      ) : (
      <>
      <div
        dir={isWhatsApp || isTelegram ? "ltr" : isInstagram || isMessenger ? (lang === "ar" ? "rtl" : "ltr") : undefined}
        className={cn("relative flex items-center gap-3 px-4 shrink-0", isWhatsApp ? "h-[60px] px-4" : isTelegram ? "h-[66px] px-5" : isInstagram ? "h-[64px] px-4" : isMessenger ? "h-16 px-5" : "h-14")}
        style={isApp ? { background: "hsl(var(--card))", borderBottom: "1px solid hsl(var(--border))" } : { background: th.headerBg, color: th.headerText, borderBottom: (isWhatsApp || isTelegram || isInstagram || isMessenger) ? "1px solid " + th.divider : undefined }}
      >
        {isInstagram && onBack && (
          <button type="button" onClick={onBack} aria-label={lang === "ar" ? "رجوع" : "Back"} className="grid h-9 w-9 shrink-0 place-items-center rounded-full md:hidden"><IgBack className="rtl:-scale-x-100" /></button>
        )}
        {onBack && !isInstagram && (
          <button
            type="button"
            onClick={onBack}
            aria-label={t("inbox.backToChats", "Back to chats")}
            title={t("inbox.backToChats", "Back to chats")}
            className={cn("-mx-1 grid h-9 w-9 shrink-0 place-items-center rounded-full transition-colors hover:bg-[var(--ch-hover-overlay)] focus-visible:outline-none focus-visible:ring-2 lg:hidden", isWhatsApp ? "text-[color:var(--wa-text-icon)] focus-visible:ring-[color:var(--wa-green)]" : "text-[var(--ms-secondary)] focus-visible:ring-[var(--ms-accent)]")}
          >
            {lang === "ar" ? <ArrowRight className="h-5 w-5" /> : <ArrowLeft className="h-5 w-5" />}
          </button>
        )}

        {/* Customer Header clickable section */}
        <div
          role="button"
          tabIndex={0}
          onClick={() => setContactDrawerOpen(true)}
          onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setContactDrawerOpen(true); } }}
          className="flex items-center gap-3 flex-1 min-w-0 cursor-pointer select-none hover:opacity-90 transition-opacity"
          title={lang === "ar" ? "عرض تفاصيل جهة الاتصال" : "View contact details"}
        >
          {isTelegram || isInstagram || isMessenger ? (
            <ConversationAvatar conversation={conversation} className={cn("h-10 w-10 text-[14px]", isInstagram && "h-11 w-11")} />
          ) : (
            <div
              className={cn("rounded-full grid place-items-center font-semibold shrink-0 shadow-xs", isWhatsApp ? "h-10 w-10 text-[12px]" : "h-9 w-9 text-[13px]")}
              style={{ background: conversation.color, color: isWhatsApp ? "var(--wa-text-icon)" : isApp ? "hsl(var(--primary-foreground))" : "var(--ch-on-accent)" }}
            >
              {conversation.initials}
            </div>
          )}
          <div className="flex-1 min-w-0 text-start">
            <div dir={isWhatsApp || isTelegram || isInstagram || isMessenger ? "auto" : undefined} title={conversation.customer} className={cn("truncate", isWhatsApp ? "text-left text-[15px] font-semibold text-[color:var(--wa-text)]" : isTelegram ? "text-left text-[15px] font-medium text-[var(--tg-ink)]" : isInstagram ? "text-[14px] font-semibold text-[var(--ig-ink)]" : isMessenger ? "text-[15px] font-semibold text-[var(--ms-text)]" : "text-[14px] font-semibold", isApp && "text-foreground")}>
              {conversation.customer}
            </div>
            {isMessenger ? (
              // Messenger prints "Active now" while the customer is writing, otherwise the page name.
              <div data-testid="messenger-presence" className="truncate text-[13px] text-[var(--ms-secondary)]">
                {channel.name}
              </div>
            ) : (
              <div className={cn("truncate text-[11.5px]", isWhatsApp ? "text-left text-[color:var(--wa-text-secondary)]" : isTelegram ? "text-[var(--tg-secondary-2)]" : isInstagram ? "text-[var(--ig-faint)]" : "text-muted-foreground")}>
                {headerContextLine(conversation, channel, lang, t, assignees, currentUserId)}
              </div>
            )}
          </div>
        </div>

        {/* Action icons in header */}
        {isMessenger && (
          <button
            type="button"
            aria-label={lang === "ar" ? "تغيير ثيم المحادثة" : "Change chat theme"}
            aria-expanded={themePickerOpen}
            aria-haspopup="dialog"
            onClick={() => setThemePickerOpen((open) => !open)}
            className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ms-secondary)] transition-colors hover:bg-[var(--ms-hover)] focus-visible:outline-none focus-visible:ring-2"
            style={{ color: messengerTheme.accent, "--tw-ring-color": messengerTheme.accent }}
          >
            <Palette className="h-[18px] w-[18px]" />
          </button>
        )}

        {!isInstagram && (
          <AssignmentMenu
            conversation={conversation}
            assignees={assignees}
            assigneesError={assigneesError}
            currentUserId={currentUserId}
            lang={lang}
            assigning={assigning}
            onAssign={onAssign}
            onOpen={() => onLoadAssignees?.(conversation?.channel || channel?.id)}
          />
        )}

        {!isInstagram && (
          <button
            type="button"
            data-testid="conversation-notes-button"
            aria-expanded={notesOpen}
            aria-label={lang === "ar" ? "ملاحظات داخلية" : "Internal notes"}
            title={lang === "ar" ? "ملاحظات داخلية" : "Internal notes"}
            onClick={() => setNotesOpen((value) => !value)}
            className={cn("inbox-press flex shrink-0 items-center gap-1.5 rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40", isMessenger ? "grid h-9 w-9 place-items-center text-[var(--ms-secondary)] hover:bg-[var(--ms-hover)]" : "border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground hover:bg-surface")}
            style={isMessenger ? { color: messengerTheme.accent } : undefined}
          >
            {isMessenger ? <NotebookPen className="h-[18px] w-[18px]" /> : (lang === "ar" ? "ملاحظات داخلية" : "Internal notes")}
          </button>
        )}

        {isInstagram && (
          <button
            type="button"
            data-testid="ig-biz-tools-toggle"
            aria-expanded={showBizTools}
            aria-label={lang === "ar" ? "أدوات المحادثة" : "Conversation tools"}
            title={lang === "ar" ? "أدوات المحادثة" : "Conversation tools"}
            onClick={() => setBizToolsOpen(!showBizTools)}
            className={cn("inbox-press grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ig-ink)] transition-colors hover:bg-[var(--ig-hover-2)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ig-accent)]", showBizTools && "bg-[var(--ig-hover-2)]")}
          >
            <Briefcase className="h-[18px] w-[18px]" />
          </button>
        )}

        {(
          <button
            type="button"
            aria-label={t("inbox.searchMessages", "Search messages")}
            aria-expanded={searchOpen}
            onClick={() => { setSearchOpen((open) => !open); setSearchQuery(""); }}
            className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2", isWhatsApp ? "text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] focus-visible:ring-[color:var(--wa-green)]" : isInstagram ? "text-[var(--ig-ink)] hover:bg-[var(--ig-hover-2)] focus-visible:ring-[var(--ig-accent)]" : isMessenger ? "hover:bg-[var(--ms-hover)] focus-visible:ring-[var(--ms-accent)]" : "text-[var(--tg-muted)] hover:bg-[var(--tg-row-hover)] focus-visible:ring-[var(--tg-check)]")}
            style={isMessenger ? { color: messengerTheme.accent } : undefined}
          >
            <Search className="h-[18px] w-[18px]" />
          </button>
        )}

        <button
          type="button"
          onClick={() => setContactDrawerOpen(true)}
          title={isInstagram ? (lang === "ar" ? "معلومات المحادثة" : "Conversation information") : lang === "ar" ? "خيارات المحادثة والملف الشخصي" : "Chat options & Profile"}
          aria-label={isInstagram ? (lang === "ar" ? "معلومات المحادثة" : "Conversation information") : lang === "ar" ? "خيارات المحادثة والملف الشخصي" : "Chat options & Profile"}
          className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-full transition-colors", isInstagram ? "text-[var(--ig-text)] hover:opacity-60" : "hover:bg-[var(--ch-hover-overlay)] text-muted-foreground")}
        >
          {isInstagram ? <IgInfo /> : <MoreVertical className="h-[18px] w-[18px]" />}
        </button>
      </div>

      </>
      )}

      {isWhatsApp && (
        // Assignment is FIHRIST's, not WhatsApp's: it lives in this thin
        // row OUTSIDE the platform header, whose buttons stay exactly
        // identity/search/more (the fidelity contract).
        <div
          dir={lang === "ar" ? "rtl" : "ltr"}
          data-testid="assignment-row"
          className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-[color:var(--wa-divider)] bg-[var(--wa-bg-panel)] px-3 py-1 [&>*]:shrink-0"
        >
          <span className="text-[12px] font-medium text-[color:var(--wa-text-secondary)]">
            {lang === "ar" ? "المسؤول عن المحادثة" : "Conversation owner"}
          </span>
          <AssignmentMenu
            conversation={conversation}
            assignees={assignees}
            assigneesError={assigneesError}
            currentUserId={currentUserId}
            lang={lang}
            assigning={assigning}
            onAssign={onAssign}
            onOpen={() => onLoadAssignees?.(conversation?.channel || channel?.id)}
          />
          <button
            type="button"
            data-testid="conversation-notes-button"
            aria-expanded={notesOpen}
            onClick={() => setNotesOpen((value) => !value)}
            className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          >
            {lang === "ar" ? "ملاحظات داخلية" : "Internal notes"}
          </button>
          {isWebchat && (
            <>
              <button
                type="button"
                data-testid="webchat-request-csat"
                onClick={() => void requestWebchatCsat()}
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                <Star className="h-3.5 w-3.5" />{lang === "ar" ? "اطلب تقييم الزائر" : "Ask visitor to rate"}
              </button>
              <button
                type="button"
                data-testid="webchat-block-toggle"
                onClick={() => void toggleWebchatBlock()}
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                {webchatPresence.blocked
                  ? (lang === "ar" ? "فك حظر الزائر" : "Unblock visitor")
                  : (lang === "ar" ? "حظر الزائر" : "Block visitor")}
              </button>
            </>
          )}
          {onToggleConversationClosed && (
            <CloseConversationButton
              conversation={conversation}
              lang={lang}
              busy={conversationStatusBusy}
              onToggle={onToggleConversationClosed}
            />
          )}
          <InboxToolsRow
            conversation={conversation}
            channel={conversation.channel || channel?.id}
            lang={lang}
            onInsert={(body) => setText((prev) => (prev ? `${prev}\n${body}` : body))}
          />
          <span className="ms-auto">{headerAction}</span>
        </div>
      )}

      {!isWhatsApp && showBizTools && (
        <div data-testid="biz-tools-strip" className="inbox-menu-in no-scrollbar flex shrink-0 flex-nowrap items-center justify-start gap-1.5 overflow-x-auto border-b border-border/60 bg-card px-3 py-1 [&>*]:shrink-0">
          {isInstagram && (
            <>
              <AssignmentMenu
                conversation={conversation}
                assignees={assignees}
                assigneesError={assigneesError}
                currentUserId={currentUserId}
                lang={lang}
                assigning={assigning}
                onAssign={onAssign}
                onOpen={() => onLoadAssignees?.(conversation?.channel || channel?.id)}
              />
              <button
                type="button"
                data-testid="conversation-notes-button"
                aria-expanded={notesOpen}
                onClick={() => setNotesOpen((value) => !value)}
                className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
              >
                {lang === "ar" ? "ملاحظات داخلية" : "Internal notes"}
              </button>
            </>
          )}
          <InboxToolsRow
            conversation={conversation}
            channel={conversation.channel || channel?.id}
            lang={lang}
            onInsert={(body) => setText((prev) => (prev ? `${prev}\n${body}` : body))}
          />
          {isMessenger && (
            <button
              type="button"
              data-testid="messenger-request-feedback"
              onClick={() => void requestMessengerFeedback()}
              className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
            >
              <Star className="h-3.5 w-3.5" />{lang === "ar" ? "اطلب تقييم العميل" : "Ask for a rating"}
            </button>
          )}
          {onToggleConversationClosed && (
            <CloseConversationButton
              conversation={conversation}
              lang={lang}
              busy={conversationStatusBusy}
              onToggle={onToggleConversationClosed}
            />
          )}
          {headerAction}
        </div>
      )}
      {isWebchat && webchatNotice && (
        <p role="status" data-testid="webchat-notice" dir={lang === "ar" ? "rtl" : "ltr"} className="shrink-0 border-b border-border/60 bg-card px-4 py-1.5 text-[12px] text-muted-foreground">{webchatNotice}</p>
      )}
      {isWebchat && webchatPresence.visitor_typing && (
        <p role="status" data-testid="webchat-visitor-typing" dir={lang === "ar" ? "rtl" : "ltr"} className="flex shrink-0 items-center gap-2 border-b border-border/60 bg-card px-4 py-1.5 text-[12px] text-muted-foreground">
          <span className="flex gap-1" aria-hidden="true">
            <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-current" />
            <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-current" />
            <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-current" />
          </span>
          {lang === "ar" ? "الزائر بيكتب…" : "Visitor is typing…"}
        </p>
      )}
      {isMessenger && feedbackNotice && (
        <p role="status" data-testid="messenger-feedback-notice" dir={lang === "ar" ? "rtl" : "ltr"} className="shrink-0 border-b border-border/60 bg-card px-4 py-1.5 text-[12px] text-muted-foreground">{feedbackNotice}</p>
      )}

      {conversation.backendStatus === "closed" && (
        <div
          role="status"
          data-testid="conversation-closed-notice"
          dir={lang === "ar" ? "rtl" : "ltr"}
          className="shrink-0 border-b border-border/60 bg-card px-4 py-1.5 text-[12px] text-muted-foreground"
        >
          {lang === "ar"
            ? "المحادثة دي مغلقة، فمش هتقدر تبعت عليها. إعادة فتحها ترجّع الرد على نفس المحادثة."
            : "This conversation is closed, so you cannot reply on it. Reopening it brings back replies on the same thread."}
        </div>
      )}

      {notesOpen && conversation?.id && (
        <ConversationNotesPanel
          conversationId={conversation.id}
          channel={conversation.channel || channel?.id}
          lang={lang}
          currentUserId={currentUserId}
          onClose={() => setNotesOpen(false)}
        />
      )}

      {/* Messenger Theme Dialog */}
      {isMessenger && themePickerOpen && (
        <div role="dialog" aria-label={lang === "ar" ? "ثيم المحادثة" : "Chat theme"} onKeyDown={(e) => { if (e.key === "Escape") setThemePickerOpen(false); }} className="absolute left-3 top-[60px] z-30 w-[280px] rounded-xl border border-[var(--ms-divider)] bg-[var(--ms-bg)] p-3 shadow-[0_8px_28px_var(--ch-shadow)]">
          <div className="mb-1 text-[13px] font-semibold text-[var(--ms-text)]">{lang === "ar" ? "لون المحادثة" : "Chat color"}</div>
          <p className="mb-2.5 text-[11px] text-[var(--ms-secondary)]">{lang === "ar" ? "يتغير الشكل في واجهة الرسائل." : "Changes the appearance in this inbox."}</p>
          <div className="grid grid-cols-2 gap-1">
            {MESSENGER_CHAT_THEMES.map((theme) => (
              <button
                key={theme.id}
                type="button"
                aria-label={theme.name[lang === "ar" ? "ar" : "en"]}
                aria-pressed={messengerTheme.id === theme.id}
                title={theme.name[lang === "ar" ? "ar" : "en"]}
                onClick={() => { onMessengerThemeChange?.(theme.id); setThemePickerOpen(false); }}
                className={cn("flex min-w-0 items-center gap-3 rounded-lg px-2 py-1.5 text-[11px] text-[var(--ms-secondary)] hover:bg-[var(--ms-hover)] focus-visible:outline-none focus-visible:ring-2", messengerTheme.id === theme.id && "bg-[var(--ms-hover)]")}
                style={{ "--tw-ring-color": theme.accent }}
              >
                <span className={cn("grid h-8 w-8 shrink-0 place-items-center rounded-full border-2 border-[var(--ms-bg)] shadow-[0_0_0_1px_var(--ch-shadow-ring)]", messengerTheme.id === theme.id && "ring-2 ring-offset-1")} style={{ background: theme.accent, "--tw-ring-color": theme.accent }}>
                  {messengerTheme.id === theme.id && <Check className="h-4 w-4 text-white" />}
                </span>
                <span className="truncate">{theme.name[lang === "ar" ? "ar" : "en"]}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Search Messages in Chat */}
      {searchOpen && (
        <div className={cn("flex h-12 shrink-0 items-center gap-3 border-b bg-[var(--wa-bg-panel)] px-3", isWhatsApp ? "border-[color:var(--wa-divider)]" : isInstagram ? "border-[var(--ig-border)]" : isMessenger ? "border-[var(--ms-divider)]" : "border-[var(--tg-divider-2)]")}>
          <Search className={cn("h-4 w-4 shrink-0", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : isInstagram ? "text-[var(--ig-faint)]" : isMessenger ? "text-[var(--ms-secondary)]" : "text-[var(--tg-muted)]")} />
          <input
            type="search"
            autoFocus
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            dir={lang === "ar" ? "rtl" : "ltr"}
            aria-label={t("inbox.searchMessages", "Search messages")}
            placeholder={t("inbox.searchMessages", "Search messages")}
            className={cn("min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-[var(--wa-text-faint)]", isWhatsApp ? "text-[color:var(--wa-text)]" : "text-[var(--tg-ink)]", lang === "ar" ? "text-right" : "text-left")}
          />
          {searchQuery.trim() && (
            <span role="status" className="shrink-0 text-[11.5px] tabular-nums text-[var(--wa-text-secondary)]">
              {lang === "ar"
                ? `${visibleMessages.length} من ${allMessages.length} رسالة محمّلة`
                : `${visibleMessages.length} of ${allMessages.length} loaded messages`}
            </span>
          )}
          {searchQuery && (
            <button type="button" onClick={() => setSearchQuery("")} aria-label={t("common.clear", "Clear search")} className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--wa-text-secondary)] hover:bg-[var(--wa-bg-hover)]">
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      )}

      {/* The link to the merchant's own phone app is a channel fact, not a conversation one:
          a thread that quietly stops updating needs to say why, right where it stopped. */}
      {isWhatsApp && !hideConnectionNotices && <CoexistenceBanner lang={lang} />}

      {/* Messages Scroll Area */}
      <div
        ref={scrollRef}
        onScroll={handleMessagesScroll}
        className={cn(
          "flex-1 min-h-0 overflow-y-auto scrollbar-thin px-4 py-3",
          // Messenger spaces its own bubbles (2px inside a run, 8px between runs), so it takes no blanket gap.
          !isMessenger && !isInstagram && "space-y-4",
          isWhatsApp && "px-5 py-4 space-y-4",
          isTelegram && "px-4 py-3 space-y-4 sm:px-6 sm:py-4 telegram-transient-scrollbar",
          isTelegram && telegramMessagesScrolling && "is-scrolling"
        )}
        style={messageBackgroundStyle}
        data-testid="chat-wallpaper"
      >
        {loadingOlderMessages && <div role="status" className="py-2 text-center text-[11.5px] text-muted-foreground">{t("common.loading")}</div>}
        {isInstagram && !hasOlderMessages && !loadingMessages && !searchQuery.trim() && (
          <div data-testid="ig-thread-intro" className="flex flex-col items-center px-4 pb-2 pt-3 text-center">
            <IgAvatar src={conversation.avatarUrl} size={48} />
            <p dir="auto" className="mt-1.5 flex max-w-full items-center gap-1 break-words text-[15px] font-semibold text-[var(--ig-text)]">{conversation.customer}{conversation.verified && <IgVerified size={14} />}</p>
            <p className="text-[13px] text-[var(--ig-secondary)]"><span dir="ltr">{String(conversation.handle || "").replace(/^@/, "") || "Instagram"}</span> · Instagram</p>
            {onViewProfile && <button type="button" onClick={onViewProfile} className="ig-fill mt-2.5 inline-flex h-8 items-center rounded-[8px] px-4 text-[14px] font-semibold leading-[18px] text-[var(--ig-text)] [--ig-fill:var(--ig-button)] [--ig-fill-hover:var(--ig-button-hover)]">{lang === "ar" ? "عرض الملف الشخصي" : "View profile"}</button>}
          </div>
        )}
        {loadingMessages && (conversation.messages || []).length === 0 && (
          <div role="status" aria-label={t("common.loading")} data-testid="messages-loading" className="mx-auto w-full max-w-[560px] space-y-2.5 py-4">
            {[58, 42, 66].map((width, index) => (
              <div key={width} aria-hidden="true" className={cn("flex", index === 1 ? "justify-end" : "justify-start")}>
                <span className="block h-9 animate-pulse rounded-[18px] bg-[var(--ig-fill)]" style={{ width: `${width}%` }} />
              </div>
            ))}
            <span aria-hidden="true" className="flex gap-1 px-2 pt-1">
              <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-[var(--ig-secondary)]" />
              <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-[var(--ig-secondary)]" />
              <span className="inbox-typing-dot h-1.5 w-1.5 rounded-full bg-[var(--ig-secondary)]" />
            </span>
            <span className="sr-only">{t("common.loading")}</span>
          </div>
        )}
        {messagesError && (
          <div role="alert" className="mx-auto mb-3 max-w-lg rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-center text-[12.5px] text-destructive">
            <span>{messagesError}</span>
            <button type="button" onClick={onRetryMessages} className="ml-2 font-medium underline">
              {t("common.retry", "Retry")}
            </button>
          </div>
        )}
        {isMessenger && !loadingMessages && !messagesError && (conversation.messages || []).length === 0 && (
          <div data-testid="messenger-empty" role="status" className="flex flex-col items-center gap-3 py-12">
            <ConversationAvatar conversation={conversation} className="h-[60px] w-[60px] text-[20px]" />
            <div dir="auto" className="text-[17px] font-bold text-[var(--ms-text)]">{conversation.customer || conversation.name}</div>
          </div>
        )}
        {!isMessenger && !loadingMessages && !messagesError && (conversation.messages || []).length === 0 && !isInstagram && (
          <div className="py-10 text-center text-[12.5px] text-muted-foreground">
            {t("inbox.noMessages", "No messages are available for this conversation yet.")}
          </div>
        )}
        {searchQuery.trim() && visibleMessages.length === 0 && (
          <div className="py-8 text-center text-[12.5px] text-[var(--wa-text-secondary)]">{t("inbox.noMessageMatches", "No matching messages")}</div>
        )}

        {visibleMessages.map((m, index) => {
          const dayKey = isWhatsApp || isInstagram || isMessenger || isTelegram ? getMessageDayKey(m.createdAt) : "";
          const previousDayKey = (isWhatsApp || isInstagram || isMessenger || isTelegram) && index > 0 ? getMessageDayKey(visibleMessages[index - 1].createdAt) : "";
          // A run of bubbles from one person is one visual group in Messenger.
          const messengerRow = isMessenger ? messengerGroup(visibleMessages, index) : null;
          // Instagram stacks a run of bubbles from one person 2px apart, like its own thread.
          const instagramRow = isInstagram ? instagramGroup(visibleMessages, index) : null;
          return (
            <React.Fragment key={m.id}>
              {isMessenger ? (
                messengerTimeDivider(visibleMessages, index) && (
                  <div data-testid="messenger-time-divider" className="flex justify-center py-3">
                    <span dir="auto" className="text-[12px] font-medium text-[var(--ms-secondary)]">
                      {dayKey !== previousDayKey ? `${formatWhatsAppDay(m.createdAt, lang, t)} ${messengerClockTime(m.createdAt, lang) || m.time}` : messengerClockTime(m.createdAt, lang) || m.time}
                    </span>
                  </div>
                )
              ) : dayKey && dayKey !== previousDayKey && (
                <div className={cn("flex justify-center", isInstagram ? "py-3" : "py-1.5")} aria-label={formatWhatsAppDay(m.createdAt, lang, t)}>
                  {/* Instagram prints the day as plain grey text, no pill and no shadow. */}
                  <span className={cn(isInstagram ? "text-[12px] text-[var(--ig-secondary)]" : "rounded-lg px-3 py-1.5 text-[12.5px] shadow-[0_1px_0.5px_var(--ch-shadow-soft)]", !isInstagram && (!isTelegram && !isMessenger && isWhatsApp ? "bg-[var(--wa-bg-panel)] text-[color:var(--wa-text-secondary)]" : "bg-[var(--ch-pill)] font-medium"), !isInstagram && (isTelegram ? "text-[var(--tg-secondary)]" : isMessenger ? "text-[var(--ms-secondary)]" : !isWhatsApp && "text-[var(--wa-text-icon)]"))}>
                    {formatWhatsAppDay(m.createdAt, lang, t)}
                  </span>
                </div>
              )}
              <Bubble
                m={m}
                isApp={isApp}
                isWhatsApp={isWhatsApp}
                isInstagram={isInstagram}
                isMessenger={isMessenger}
                isTelegram={isTelegram}
                lang={lang}
                t={t}
                th={th}
                conversation={conversation}
                onReply={setReplyingTo}
                onReact={onReact}
                onRetry={onRetryMessage ? handleRetryFailed : undefined}
                onOpenImage={setViewerId}
                showSeen={isInstagram && m.status === "read" && m.id === lastSentId}
                showSent={isInstagram && ["sent", "delivered"].includes(m.status) && m.id === lastSentId}
                messengerRow={messengerRow}
                instagramRow={instagramRow}
                messengerTheme={messengerTheme}
                showSeenAvatar={isMessenger && m.id === messengerSeenId}
                showIncomingAvatar={isMessenger && m.side !== "out" && (index === visibleMessages.length - 1 || visibleMessages[index + 1]?.side === "out")}
              />
              {m.side === "out" && m.status === "failed" && !isMessenger && (
                <FailedSendRow m={m} lang={lang} t={t} onRetry={onRetryMessage ? handleRetryFailed : undefined} />
              )}
            </React.Fragment>
          );
        })}

        {messengerStatus && (
          <div data-testid="messenger-status-line" className="mt-1 px-1 text-end text-[11px] text-[var(--ms-secondary)]" dir="auto">{messengerStatus}</div>
        )}

      </div>
      {awayFromBottom && (
        <div className="pointer-events-none relative z-20 h-0">
          <button
            type="button"
            data-testid="jump-to-latest"
            onClick={() => {
              const el = scrollRef.current;
              if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
              setLastSeenId(null);
            }}
            aria-label={lang === "ar" ? "الانتقال لآخر الرسائل" : "Jump to latest messages"}
            title={lang === "ar" ? "الانتقال لآخر الرسائل" : "Jump to latest messages"}
            className="inbox-press pointer-events-auto absolute -top-14 end-4 grid h-10 w-10 place-items-center rounded-full bg-[var(--wa-bg-panel)] text-[var(--wa-text-icon)] shadow-[0_1px_4px_var(--ch-shadow-strong)] transition-colors hover:bg-[var(--wa-bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--wa-green)]"
          >
            <ChevronDownIcon size={24} />
            {unreadSince(conversation.messages, lastSeenId) > 0 && (
              <span data-testid="jump-unread" className="absolute -top-2 start-1/2 grid h-5 min-w-5 -translate-x-1/2 place-items-center rounded-full bg-[var(--wa-unread)] px-1 text-[11px] font-semibold leading-none text-white" dir="ltr">
                {unreadSince(conversation.messages, lastSeenId)}
              </span>
            )}
          </button>
        </div>
      )}

      {/* Attachment & Emoji Popovers above input */}
      <Suspense fallback={null}><ChannelEmojiStickerPicker
        isOpen={emojiPickerOpen}
        onClose={() => setEmojiPickerOpen(false)}
        onSelectEmoji={(emoji) => setText((prev) => prev + emoji)}
        onPickSticker={isWhatsApp ? (file) => { setEmojiPickerOpen(false); pickFile(file, { asSticker: true }); } : undefined}
        lang={lang}
        isWhatsApp={isWhatsApp}
        closeOnSelect={isInstagram}
      /></Suspense>

      <ChannelAttachmentMenu
        isOpen={attachmentMenuOpen && !isWhatsApp && !isInstagram}
        onClose={() => setAttachmentMenuOpen(false)}
        channelId={channel.id}
        lang={lang}
        onFileSelected={(file) => pickFile(file)}
      />

      {isWhatsApp && (
        <Suspense fallback={null}><TemplatePicker
          open={templatesOpen}
          lang={lang}
          fontFamily={WHATSAPP_FONT}
          sendError={sendError}
          onClose={closeTemplates}
          loadTemplates={async () => (await api("/message-templates?status=approved&provider=whatsapp"))?.items || []}
          onSend={async (template) => (await onSend?.(conversation.id, "", { template })) !== false}
        /></Suspense>
      )}

      {isWhatsApp && (
        <Suspense fallback={null}><InteractiveComposer
          open={interactiveOpen}
          lang={lang}
          fontFamily={WHATSAPP_FONT}
          windowOpen={composerAvailability({ lastCustomerMessageAt: conversation.lastCustomerMessageAt, now: new Date() }).canType}
          sendError={sendError}
          onClose={closeInteractive}
          onSend={async (interactive) => (await onSend?.(conversation.id, "", { interactive })) !== false}
        /></Suspense>
      )}

      {isWhatsApp && (
        <Suspense fallback={null}><ShareLocationDialog
          open={shareLocationOpen}
          lang={lang}
          fontFamily={WHATSAPP_FONT}
          windowOpen={composerAvailability({ lastCustomerMessageAt: conversation.lastCustomerMessageAt, now: new Date() }).canType}
          sendError={sendError}
          onClose={closeShareLocation}
          onSend={async (location) => (await onSend?.(conversation.id, "", { location })) !== false}
        /></Suspense>
      )}

      {isWhatsApp && (
        <Suspense fallback={null}><ShareContactDialog
          open={shareContactOpen}
          lang={lang}
          fontFamily={WHATSAPP_FONT}
          windowOpen={composerAvailability({ lastCustomerMessageAt: conversation.lastCustomerMessageAt, now: new Date() }).canType}
          sendError={sendError}
          onClose={closeShareContact}
          onSend={async (contacts) => (await onSend?.(conversation.id, "", { contacts })) !== false}
        /></Suspense>
      )}

      {isWhatsApp && attachment && (
        <AttachPreview
          file={attachment.file}
          kind={attachment.kind}
          audioUrl={attachment.audioUrl}
          busy={uploading}
          error={attachError}
          lang={lang}
          onSend={(caption) => { void sendAttachment(caption); }}
          onCancel={() => { if (attachment.audioUrl) URL.revokeObjectURL(attachment.audioUrl); setAttachment(null); setAttachError(""); }}
        />
      )}
      {isInstagram && attachment && (
        <IgAttachPreview
          file={attachment.file}
          kind={attachment.kind}
          busy={uploading}
          error={attachError}
          lang={lang}
          onSend={(caption) => { void sendAttachment(caption); }}
          onCancel={() => { setAttachment(null); setAttachError(""); }}
        />
      )}
      {(isMessenger || isTelegram || isWebchat) && attachment && (
        <ChannelAttachPreview
          channel={channel.id}
          file={attachment.file}
          kind={attachment.kind}
          busy={uploading}
          error={attachError}
          lang={lang}
          onSend={(caption) => { void sendAttachment(caption); }}
          onCancel={() => { setAttachment(null); setAttachError(""); }}
        />
      )}
      {(isMessenger || isTelegram || isWebchat) && !attachment && attachError && (
        <div role="alert" data-testid="channel-attach-pick-error" dir={lang === "ar" ? "rtl" : "ltr"} className="mx-3 mb-1 flex items-start gap-3 rounded-lg bg-[var(--wa-danger-bg)] px-3 py-2 text-[13px] text-[var(--wa-danger-text)]">
          <span className="flex-1">{attachError}</span>
          <button type="button" onClick={() => setAttachError("")} aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} className="shrink-0">×</button>
        </div>
      )}
      {isInstagram && !attachment && attachError && (
        <div role="alert" data-testid="ig-attach-pick-error" dir={lang === "ar" ? "rtl" : "ltr"} className="mx-3 mb-1 flex items-start gap-3 rounded-lg bg-[var(--ig-hover)] px-3 py-2 text-[13px] text-[var(--ig-danger)]">
          <span className="flex-1">{attachError}</span>
          <button type="button" onClick={() => setAttachError("")} aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} className="shrink-0">×</button>
        </div>
      )}
      {isWhatsApp && !attachment && attachError && (
        <div role="alert" data-testid="attach-pick-error" dir={lang === "ar" ? "rtl" : "ltr"} className="mx-3 mb-1 flex items-start gap-3 rounded-lg bg-[var(--wa-danger-bg)] px-3 py-2 text-[13px] text-[var(--wa-danger-text)]">
          <span className="flex-1">{attachError}</span>
          <button type="button" onClick={() => setAttachError("")} aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} className="shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--wa-green)]">×</button>
        </div>
      )}

        {approval && (
          <div
            role="alert" className="mx-3 mb-2 shrink-0 rounded-xl px-3.5 py-3 text-[12.5px] shadow-sm"
            style={isApp ?
              { background: "hsl(var(--warning-soft))", border: "1px solid hsl(var(--warning) / 0.3)", color: "hsl(var(--warning))" } :
              { background: "var(--ch-warn-bg)", border: "1px solid var(--ch-warn-border)", color: "var(--ch-warn-text)" }}
          >
            <div className="font-medium mb-1">{t("inbox.approval.title")}{approvalCount > 1 ? (lang === "ar" ? ` (${approvalCount} موافقات معلّقة — تُعرض واحدة تلو الأخرى)` : ` (${approvalCount} pending — shown one at a time)`) : ""}</div>
            <p className="opacity-90" title={approval.action}>{approvalActionSentence(approval.action, lang)}</p>
            {approval.payload?.arguments && approvalPayloadLines(approval.payload.arguments, t).length > 0 && (
              <dl className="mt-2 space-y-0.5 text-[11px]">
                {approvalPayloadLines(approval.payload.arguments, t).map(({ key, label, display, children }) => (
                  <div key={key} className="flex gap-3 break-words">
                    <dt className="shrink-0 font-medium">{label}</dt>
                    <dd className="min-w-0 break-all">
                      {children ? (
                        <span className="block">
                          {children.map((c) => (
                            <span key={c.key} className="block">
                              <span className="font-medium">{c.label}: </span>
                              {c.display}
                            </span>
                          ))}
                        </span>
                      ) : (
                        display
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
            <div className="flex gap-3 mt-2.5">
              <button
                type="button"
                disabled={pendingDecision}
                onClick={() => { if (window.confirm(lang === "ar" ? "اعتماد هذا الإجراء وتنفيذه؟" : "Approve and run this action?")) onApprove?.(conversation.id); }}
                className="h-8 px-3 rounded-lg text-[12px] font-medium text-white"
                style={{ background: "var(--ch-approve)" }}
              >
                {pendingDecision ? (lang === "ar" ? "جارٍ التنفيذ…" : "Working…") : t("inbox.approve")}
              </button>
              <button
                type="button"
                disabled={pendingDecision}
                onClick={() => { if (window.confirm(lang === "ar" ? "رفض هذا الإجراء؟" : "Reject this action?")) onDecline?.(conversation.id); }}
                className="h-8 px-3 rounded-lg text-[12px] font-medium"
                style={{ background: isApp ? "hsl(var(--surface))" : "var(--ch-generic-surface)", border: "1px solid var(--ch-generic-border)" }}
              >
                {t("inbox.decline")}
              </button>
            </div>
          </div>
        )}
      {/* One error, one place: while a send dialog is open it shows the
          refusal itself, so this strip stays out of the way. */}
      {(actionError || (sendError && !templatesOpen && !interactiveOpen && !shareLocationOpen && !shareContactOpen)) && (
        <div role="alert" className="mx-3 mb-2 flex shrink-0 items-start justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive">
          <span>{actionError || sendError}</span>
          <button type="button" aria-label={lang === "ar" ? "إغلاق" : "Dismiss"} onClick={() => { setActionError(""); onDismissSendError?.(); }} className="grid h-6 w-6 shrink-0 place-items-center rounded-full hover:bg-[var(--ch-hover-overlay)]"><X className="h-4 w-4" /></button>
        </div>
      )}

      {/* Input Bar */}
      <div
        className={cn("shrink-0 p-2 relative z-20", isWhatsApp && "px-0 py-0", isInstagram && "px-3 py-2", isMessenger && "px-4 py-3", isTelegram && "px-2 py-1 sm:px-3 sm:py-1.5")}
        style={isApp ? { background: "hsl(var(--card))", borderTop: "1px solid hsl(var(--border))" } : { background: isWhatsApp ? "transparent" : isTelegram ? "var(--tg-input-bg)" : isInstagram ? "var(--ig-bg)" : isMessenger ? "var(--ms-bg)" : th.inputBg, borderTop: isWhatsApp ? "none" : "1px solid " + th.inputBorder }}
      >
        {readOnlyReason && !hideConnectionNotices && (
          <div
            role="status"
            data-testid="channel-readonly-notice"
            dir={lang === "ar" ? "rtl" : "ltr"}
            className="flex items-center justify-center px-4 py-1.5 text-center text-[12.5px] font-medium text-muted-foreground"
          >
            {readOnlyReason}
          </div>
        )}
        <fieldset disabled={Boolean(readOnlyReason)} className="contents">
        {isWhatsApp && isRecordingVoice && !readOnlyReason ? (
          <VoiceRecorder
            lang={lang}
            onCancel={() => setIsRecordingVoice(false)}
            onError={(message) => setAttachError(message)}
            onDone={(file) => { setIsRecordingVoice(false); setAttachError(""); setAttachment({ file, kind: "audio", asSticker: false, audioUrl: URL.createObjectURL(file) }); }}
          />
        ) : isWhatsApp ? (
          <Composer
            value={text}
            onChange={setText}
            onSend={() => { void submitMessage(); }}
            onToggleEmoji={() => { setEmojiPickerOpen((v) => !v); setAttachmentMenuOpen(false); }}
            onCancelReply={() => setReplyingTo(null)}
            replyingTo={replyingTo}
            customerName={conversation.customer}
            lastCustomerMessageAt={conversation.lastCustomerMessageAt}
            sending={sending || uploading}
            disabled={Boolean(readOnlyReason)}
            disabledReason={readOnlyReason}
            lang={lang}
            fontFamily={WHATSAPP_FONT}
            onPickFile={pickFile}
            onStartVoice={() => { setAttachError(""); setIsRecordingVoice(true); }}
            onOpenTemplates={openTemplates}
            onOpenInteractive={openInteractive}
            onOpenLocation={openShareLocation}
            onOpenContact={openShareContact}
          />
        ) : isTelegram ? (
          <>
          {quickOpen && <IgQuickReplies items={quickReplies} onChange={setQuickReplies} onClose={() => setQuickOpen(false)} lang={lang} channel="telegram" />}
          {pollOpen && (
            <div data-testid="telegram-poll-panel" className="inbox-menu-in mb-2 rounded-xl bg-[var(--tg-panel)] p-3 shadow" dir={lang === "ar" ? "rtl" : "ltr"}>
              <input value={pollQuestion} onChange={(e) => setPollQuestion(e.target.value)} placeholder={lang === "ar" ? "سؤال الاستطلاع" : "Poll question"} className="mb-2 w-full rounded-lg border px-3 py-2 text-[14px]" />
              <textarea value={pollOptions} onChange={(e) => setPollOptions(e.target.value)} placeholder={lang === "ar" ? "كل اختيار في سطر" : "One option per line"} rows={3} className="w-full rounded-lg border px-3 py-2 text-[14px]" />
              <div className="mt-2 flex gap-2">
                <button type="button" data-testid="telegram-poll-send" className="inbox-press rounded-full bg-[var(--tg-accent)] px-4 py-1.5 text-[13px] font-semibold text-white disabled:opacity-50" disabled={!pollQuestion.trim() || pollOptions.split("\n").filter((o) => o.trim()).length < 2} onClick={async () => { try { await api(`/conversations/${conversation.id}/telegram/poll`, { method: "POST", body: { question: pollQuestion.trim(), options: pollOptions.split("\n").map((o) => o.trim()).filter(Boolean) } }); setPollOpen(false); setPollQuestion(""); setPollOptions(""); } catch { setAttachError(lang === "ar" ? "تعذر إرسال الاستطلاع" : "Could not send poll"); } }}>{lang === "ar" ? "إرسال الاستطلاع" : "Send poll"}</button>
                <button type="button" className="rounded-full px-3 py-1.5 text-[13px]" onClick={() => setPollOpen(false)}>{lang === "ar" ? "إلغاء" : "Cancel"}</button>
              </div>
            </div>
          )}
          <div dir="ltr" className="flex min-h-10 items-end gap-1 rounded-md bg-[var(--tg-panel)] px-2 py-0.5 sm:min-h-11 sm:gap-3 sm:px-3" style={{ boxShadow: "0 1px 2px var(--ch-shadow-ring)" }}>
            <button
              type="button"
              onClick={() => setAttachmentMenuOpen((v) => !v)}
              aria-label={lang === "ar" ? "المرفقات" : "Attachments"}
              title={lang === "ar" ? "المرفقات" : "Attachments"}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--tg-muted)] hover:bg-[var(--tg-hover)] hover:text-[var(--tg-accent)] transition-colors"
            >
              <Paperclip className="h-[21px] w-[21px]" />
            </button>
            <AutoTextarea
              value={text}
              onChange={setText}
              dir={lang === "ar" ? "rtl" : "ltr"}
              onSubmit={() => { void submitMessage(); }}
              placeholder={t("inbox.typeMessage")}
              ariaLabel={t("inbox.typeMessage")}
              disabled={sending}
              className={cn("min-w-0 flex-1 bg-transparent px-2 py-2 text-[14px] text-[var(--tg-ink)] focus:outline-none placeholder:text-[var(--tg-muted)]", lang === "ar" ? "text-right" : "text-left")}
            />
            <button
              type="button"
              onClick={() => setEmojiPickerOpen((v) => !v)}
              aria-label={lang === "ar" ? "الرموز والاستيكرز" : "Emoji picker"}
              title={lang === "ar" ? "الرموز والاستيكرز" : "Emoji picker"}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--tg-muted)] hover:bg-[var(--tg-hover)] hover:text-[var(--tg-accent)] transition-colors"
            >
              <Smile className="h-[21px] w-[21px]" />
            </button>
            <button type="button" data-testid="telegram-poll-toggle" onClick={() => { setPollOpen((v) => !v); setQuickOpen(false); }} className="shrink-0 rounded-full px-2 py-1 text-[12px] font-semibold text-[var(--tg-muted)] hover:bg-[var(--tg-hover)]">{lang === "ar" ? "استطلاع" : "Poll"}</button>
            {text.trim() && (
              <>
              <button type="button" data-testid="telegram-quick-toggle" aria-pressed={quickOpen} onClick={() => { if (!quickOpen && !quickReplies.length) setQuickReplies([""]); setQuickOpen((v) => !v); setPollOpen(false); }} className="shrink-0 rounded-full px-2 py-1 text-[12px] font-semibold text-[var(--tg-accent)] hover:bg-[var(--tg-hover)]">{lang === "ar" ? "أزرار" : "Buttons"}</button>
              <button
                type="button"
                onClick={() => { void submitMessage(); }}
                disabled={sending || Boolean(quickReplyProblem(quickReplies, lang))}
                aria-label={t("inbox.send")}
                title={t("inbox.send")}
                className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--tg-accent)] hover:bg-[var(--tg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--tg-accent)]"
              >
                <ArrowUpRight className="h-[19px] w-[19px]" />
              </button>
              </>
            )}
          </div>
          </>
        ) : isInstagram ? (
          isRecordingVoice ? (
            <MessengerVoiceRecorder
              lang={lang}
              accent="var(--ig-accent)"
              provider="Instagram"
              onCancel={() => setIsRecordingVoice(false)}
              onError={(message) => setAttachError(message)}
              onDone={(file) => { setIsRecordingVoice(false); setAttachError(""); setAttachment({ file, kind: "audio", asSticker: false }); }}
            />
          ) : (
          <>
          {replyingTo && (
            <div data-testid="ig-reply-bar" dir={lang === "ar" ? "rtl" : "ltr"} className="mb-1 flex items-center gap-3 rounded-xl bg-[var(--ig-hover-2)] px-3 py-1.5">
              <div className="min-w-0 flex-1 border-s-2 border-[var(--ig-border)] ps-2">
                <div className="text-[12px] font-semibold text-[var(--ig-ink)]">{lang === "ar" ? `الرد على ${replyingTo.side === "out" ? "نفسك" : conversation.customer}` : `Replying to ${replyingTo.side === "out" ? "yourself" : conversation.customer}`}</div>
                <div className="truncate text-[12px] text-[var(--ig-faint)]" dir="auto">{instagramQuoteText(replyingTo, lang)}</div>
              </div>
              <button type="button" data-testid="ig-reply-cancel" onClick={() => setReplyingTo(null)} aria-label={lang === "ar" ? "إلغاء الرد" : "Cancel reply"} className="grid h-6 w-6 shrink-0 place-items-center rounded-full text-[var(--ig-faint)] hover:bg-[var(--ms-divider)]"><X className="h-4 w-4" /></button>
            </div>
          )}
          {quickOpen && <IgQuickReplies items={quickReplies} onChange={setQuickReplies} onClose={() => setQuickOpen(false)} lang={lang} />}
          <div dir={lang === "ar" ? "rtl" : "ltr"} data-testid="ig-composer" className="inbox-composer flex min-h-[46px] items-end gap-1 rounded-[23px] border border-[var(--ig-border)] bg-[var(--ig-bg)] px-3 py-0.5">
            <button
              type="button"
              onClick={() => { setEmojiPickerOpen((v) => !v); setIgAttachMenuOpen(false); }}
              aria-label={lang === "ar" ? "الرموز التعبيرية" : "Emoji picker"}
              title={lang === "ar" ? "الرموز التعبيرية" : "Emoji picker"}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ig-ink)] hover:bg-[var(--ig-hover-2)] transition-colors"
            >
              <Smile className="h-[21px] w-[21px]" />
            </button>
            <AutoTextarea
              value={text}
              onChange={(value) => { setText(value); if (value.trim()) setIgAttachMenuOpen(false); }}
              dir="auto"
              onSubmit={() => { void submitMessage(); }}
              placeholder={t("inbox.typeMessage")}
              ariaLabel={t("inbox.typeMessage")}
              disabled={sending}
              className="no-scrollbar min-w-0 flex-1 bg-transparent px-2 py-2.5 text-start text-[13px] text-[var(--ig-ink)] outline-none placeholder:text-[var(--ig-faint)]"
            />
            {!text.trim() ? (
              <div className="flex items-center gap-1">
                <input ref={igFileInput} type="file" accept={IG_ACCEPT} hidden data-testid="ig-chat-file-input"
                  onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) pickFile(f); }} />
                <span className="relative shrink-0">
                  <button
                    type="button"
                    data-testid="ig-attach-button"
                    aria-haspopup="menu"
                    aria-expanded={igAttachMenuOpen}
                    onClick={() => { setIgAttachMenuOpen((v) => !v); setEmojiPickerOpen(false); }}
                    disabled={sending || uploading}
                    aria-label={lang === "ar" ? "إرسال صور أو ملفات" : "Media attachment"}
                    title={lang === "ar" ? "إرسال صور أو ملفات" : "Media attachment"}
                    className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ig-ink)] hover:bg-[var(--ig-hover-2)] transition-colors disabled:opacity-50"
                  >
                    <ImageIcon className="h-[19px] w-[19px]" />
                  </button>
                  {igAttachMenuOpen && (
                    <span role="menu" aria-label={lang === "ar" ? "خيارات المرفقات" : "Attachment options"} data-testid="ig-attach-menu"
                      className="inbox-menu-in absolute bottom-11 end-0 z-40 block w-[220px] overflow-hidden rounded-xl bg-white py-1.5 text-[14px] text-[var(--ig-ink)] shadow-xl ring-1 ring-[var(--ig-border)]">
                      {[
                        ["media", lang === "ar" ? "صور وفيديو" : "Photos & videos", ".jpg,.jpeg,.png,.mp4,.mov,.webm,.ogg,.avi"],
                        ["document", lang === "ar" ? "ملف PDF" : "PDF file", ".pdf"],
                        ["audio", lang === "ar" ? "ملف صوتي" : "Audio file", ".aac,.m4a,.wav"],
                      ].map(([id, label, accept]) => (
                        <button key={id} type="button" role="menuitem" data-testid={`ig-attach-${id}`}
                          className="flex w-full items-center gap-3 px-4 py-2 text-start hover:bg-[var(--ig-hover)]"
                          onClick={() => { setIgAttachMenuOpen(false); if (igFileInput.current) { igFileInput.current.accept = accept; igFileInput.current.click(); } }}>
                          {label}
                        </button>
                      ))}
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  data-testid="ig-send-voice"
                  onClick={() => { setAttachError(""); setIsRecordingVoice(true); }}
                  disabled={sending || uploading}
                  aria-label={lang === "ar" ? "تسجيل رسالة صوتية" : "Record a voice message"}
                  title={lang === "ar" ? "تسجيل رسالة صوتية" : "Record a voice message"}
                  className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ig-ink)] hover:bg-[var(--ig-hover-2)] transition-colors disabled:opacity-50"
                >
                  <Mic className="h-[19px] w-[19px]" />
                </button>
                <button
                  type="button"
                  data-testid="ig-send-heart"
                  onClick={() => { if (window.confirm(lang === "ar" ? "إرسال قلب لهذا العميل؟" : "Send a heart to this customer?")) void onSend?.(conversation.id, "", { heart: true }); }}
                  disabled={sending}
                  aria-label={lang === "ar" ? "إرسال قلب" : "Send a heart"}
                  title={lang === "ar" ? "إرسال قلب" : "Send a heart"}
                  className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[var(--ig-ink)] hover:bg-[var(--ig-hover-2)] transition-colors disabled:opacity-50"
                >
                  <Heart className="h-[19px] w-[19px]" />
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  data-testid="ig-quick-toggle"
                  aria-pressed={quickOpen}
                  onClick={() => { if (!quickOpen && !quickReplies.length) setQuickReplies([""]); setQuickOpen((v) => !v); }}
                  className={cn("shrink-0 rounded-full px-2.5 py-1 text-[12px] font-semibold hover:bg-[var(--ig-hover)]", quickReplies.some((q) => q.trim()) ? "text-[var(--ig-accent)]" : "text-[var(--ig-secondary)]")}
                >
                  {lang === "ar" ? "أزرار" : "Buttons"}{quickReplies.filter((q) => q.trim()).length ? ` (${quickReplies.filter((q) => q.trim()).length})` : ""}
                </button>
                <button
                  type="button"
                  onClick={() => { void submitMessage(); }}
                  disabled={sending || Boolean(quickReplyProblem(quickReplies, lang))}
                  aria-label={t("inbox.send")}
                  title={quickReplyProblem(quickReplies, lang) || t("inbox.send")}
                  className="shrink-0 px-2 text-[13px] font-semibold text-[var(--ig-accent)] hover:opacity-80 disabled:opacity-50"
                >
                  {lang === "ar" ? "إرسال" : "Send"}
                </button>
              </div>
            )}
          </div>
          </>
          )
        ) : isMessenger ? (
          <>
          {replyingTo && (
            <div data-testid="messenger-reply-bar" dir={lang === "ar" ? "rtl" : "ltr"} className="mb-1 flex items-center gap-3 rounded-xl bg-[var(--ms-hover)] px-3 py-1.5">
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold text-[var(--ms-text)]">{lang === "ar" ? `الرد على ${replyingTo.side === "out" ? "نفسك" : conversation.customer}` : `Replying to ${replyingTo.side === "out" ? "yourself" : conversation.customer}`}</div>
                <div className="truncate text-[12px] text-[var(--ms-secondary)]" dir="auto">{messengerQuoteText({ body: replyingTo.text, content_type: replyingTo.contentType }, lang)}</div>
              </div>
              <button type="button" data-testid="messenger-reply-cancel" onClick={() => setReplyingTo(null)} aria-label={lang === "ar" ? "إلغاء الرد" : "Cancel reply"} className="grid h-6 w-6 shrink-0 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--ms-divider)]"><X className="h-4 w-4" /></button>
            </div>
          )}
          {quickOpen && <IgQuickReplies items={quickReplies} onChange={setQuickReplies} onClose={() => setQuickOpen(false)} lang={lang} channel="messenger" />}
          {isRecordingVoice ? (
            <MessengerVoiceRecorder
              lang={lang}
              accent={messengerTheme.accent}
              onCancel={() => setIsRecordingVoice(false)}
              onError={(message) => setAttachError(message)}
              onDone={(file) => { setIsRecordingVoice(false); setAttachError(""); setAttachment({ file, kind: "audio", asSticker: false }); }}
            />
          ) : (
          <div dir={lang === "ar" ? "rtl" : "ltr"} data-testid="messenger-composer" className="flex min-h-9 items-center gap-0.5">
            {/* Messenger order, start to end: attach, photo, GIF, mic, then the box with its emoji button inside. */}
            <button
              type="button"
              onClick={() => { setAttachmentMenuOpen((v) => !v); setEmojiPickerOpen(false); setQuickOpen(false); }}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full hover:bg-[var(--ms-hover)]"
              style={{ color: messengerTheme.accent }}
              title={lang === "ar" ? "إرفاق ملف" : "Attach a file"}
              aria-label={lang === "ar" ? "إرفاق ملف" : "Attach a file"}
              aria-haspopup="menu"
              aria-expanded={attachmentMenuOpen}
            >
              <Paperclip className="h-5 w-5" />
            </button>
            <button
              type="button"
              data-testid="messenger-image-button"
              onClick={() => messengerImageInput.current?.click()}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full hover:bg-[var(--ms-hover)]"
              style={{ color: messengerTheme.accent }}
              title={lang === "ar" ? "إرسال صورة" : "Send a photo"}
              aria-label={lang === "ar" ? "إرسال صورة" : "Send a photo"}
            >
              <ImageIcon className="h-5 w-5" />
            </button>
            <input
              ref={messengerImageInput}
              type="file"
              accept="image/jpeg,image/png,image/gif,image/webp"
              hidden
              data-testid="messenger-image-input"
              onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) pickFile(file); }}
            />
            <button
              type="button"
              data-testid="messenger-gif-button"
              onClick={() => messengerGifInput.current?.click()}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-[11px] font-extrabold leading-none hover:bg-[var(--ms-hover)]"
              style={{ color: messengerTheme.accent }}
              title={lang === "ar" ? "إرسال GIF" : "Send a GIF"}
              aria-label={lang === "ar" ? "إرسال GIF" : "Send a GIF"}
            >
              <span className="rounded-[4px] border-2 px-1 py-[1px]" style={{ borderColor: messengerTheme.accent }}>GIF</span>
            </button>
            <input
              ref={messengerGifInput}
              type="file"
              accept="image/gif"
              hidden
              data-testid="messenger-gif-input"
              onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; if (file) pickFile(file); }}
            />
            <button
              type="button"
              data-testid="messenger-mic-button"
              onClick={() => { setAttachError(""); setIsRecordingVoice(true); }}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full hover:bg-[var(--ms-hover)]"
              style={{ color: messengerTheme.accent }}
              title={lang === "ar" ? "رسالة صوتية" : "Voice message"}
              aria-label={lang === "ar" ? "رسالة صوتية" : "Voice message"}
            >
              <Mic className="h-5 w-5" />
            </button>
            <div className="mx-1 flex min-h-9 min-w-0 flex-1 items-end rounded-[18px] bg-[var(--ms-hover)] ps-3 pe-1">
              <AutoTextarea
                value={text}
                onChange={setText}
                dir="auto"
                onSubmit={() => { void submitMessage(); }}
                placeholder={t("inbox.typeMessage")}
                ariaLabel={t("inbox.typeMessage")}
                disabled={sending}
                className={cn("min-w-0 flex-1 bg-transparent py-2 text-[15px] text-[var(--ms-text)] outline-none placeholder:text-[var(--ms-secondary)]", lang === "ar" ? "text-right" : "text-left")}
              />
              <button
                type="button"
                data-testid="messenger-emoji-button"
                onClick={() => { setEmojiPickerOpen((v) => !v); setAttachmentMenuOpen(false); setQuickOpen(false); }}
                className="grid h-7 w-7 shrink-0 place-items-center rounded-full hover:bg-[var(--ms-divider)]"
                style={{ color: messengerTheme.accent }}
                title={lang === "ar" ? "الرموز التعبيرية" : "Emoji picker"}
                aria-label={lang === "ar" ? "الرموز التعبيرية" : "Emoji picker"}
              >
                <Smile className="h-5 w-5" />
              </button>
            </div>
            {text.trim() ? (
              <>
              <button
                type="button"
                data-testid="messenger-quick-toggle"
                aria-pressed={quickOpen}
                onClick={() => { if (!quickOpen && !quickReplies.length) setQuickReplies([""]); setQuickOpen((v) => !v); setAttachmentMenuOpen(false); setEmojiPickerOpen(false); }}
                className={cn("shrink-0 rounded-full px-2.5 py-1 text-[12px] font-semibold hover:bg-[var(--ms-hover)]", quickReplies.some((q) => q.trim()) ? "text-[var(--ms-accent)]" : "text-[var(--ms-secondary)]")}
              >
                {lang === "ar" ? "أزرار" : "Buttons"}{quickReplies.filter((q) => q.trim()).length ? ` (${quickReplies.filter((q) => q.trim()).length})` : ""}
              </button>
              <button
                type="button"
                onClick={() => { void submitMessage(); }}
                disabled={sending || Boolean(quickReplyProblem(quickReplies, lang))}
                aria-label={t("inbox.send")}
                title={quickReplyProblem(quickReplies, lang) || t("inbox.send")}
                className="grid h-9 w-9 shrink-0 place-items-center rounded-full transition-opacity hover:bg-[var(--ms-hover)] disabled:cursor-not-allowed disabled:opacity-40"
                style={{ color: messengerTheme.accent }}
              >
                <Send className="h-5 w-5" />
              </button>
              </>
            ) : (
              // Messenger keeps a thumbs-up in the send slot while the box is empty.
              <button
                type="button"
                onClick={() => { if (window.confirm(lang === "ar" ? "إرسال إعجاب لهذا العميل؟" : "Send a like to this customer?")) void submitMessage("👍"); }}
                disabled={sending}
                aria-label={lang === "ar" ? "إرسال إعجاب" : "Send a like"}
                title={lang === "ar" ? "إرسال إعجاب" : "Send a like"}
                className="grid h-9 w-9 shrink-0 place-items-center rounded-full transition-opacity hover:bg-[var(--ms-hover)] disabled:cursor-not-allowed disabled:opacity-40"
                style={{ color: messengerTheme.accent }}
              >
                <ThumbsUp className="h-5 w-5" fill="currentColor" />
              </button>
            )}
          </div>
          )}
          </>
        ) : (
          <div
            className="flex items-end gap-3 rounded-[20px] px-3 py-1.5"
            style={isApp ? { background: "hsl(var(--surface))", border: "1px solid hsl(var(--border))" } : { background: "var(--ch-generic-surface)", border: "1px solid " + th.inputBorder }}
          >
            {isWebchat && (
              <button
                type="button"
                data-testid="webchat-attach-button"
                onClick={() => { setAttachmentMenuOpen((v) => !v); setEmojiPickerOpen(false); }}
                aria-label={lang === "ar" ? "إرفاق ملف" : "Attach a file"}
                title={lang === "ar" ? "إرفاق ملف" : "Attach a file"}
                aria-haspopup="menu"
                aria-expanded={attachmentMenuOpen}
                className="inbox-press grid h-9 w-9 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-[var(--ch-hover-overlay)] hover:text-foreground"
              >
                <Paperclip className="h-[19px] w-[19px]" />
              </button>
            )}
            <button
              type="button"
              onClick={() => { setEmojiPickerOpen((v) => !v); setIgAttachMenuOpen(false); }}
              aria-label={lang === "ar" ? "الرموز التعبيرية" : "Emoji picker"}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-muted-foreground hover:bg-[var(--ch-hover-overlay)]"
            >
              <Smile className="h-[19px] w-[19px]" />
            </button>
            <AutoTextarea
              value={text}
              onChange={setText}
              onSubmit={() => { void submitMessage(); }}
              placeholder={t("inbox.typeMessage")}
              ariaLabel={t("inbox.typeMessage")}
              disabled={sending}
              className="min-w-0 flex-1 bg-transparent py-1.5 text-[13px] text-foreground focus:outline-hidden"
            />
            <button
              type="button"
              onClick={() => { void submitMessage(); }}
              disabled={!text.trim() || sending}
              aria-label={t("inbox.send")}
              className={cn("grid h-8 w-8 shrink-0 place-items-center rounded-full", isApp ? "text-primary-foreground" : "text-white")}
              style={{ background: channel.accent, opacity: !text.trim() || sending ? 0.55 : 1 }}
              title={t("inbox.send")}
            >
              <ArrowUpRight className="h-4 w-4" />
            </button>
          </div>
        )}
        </fieldset>
      </div>

      {/* Contact details: WhatsApp has its own panel built from real data only. */}
      {isWhatsApp ? (
        contactDrawerOpen && (
          <ContactInfoPanel
            conversation={conversation}
            customer={waCustomer}
            lang={lang}
            formatMoney={formatCurrency}
            onClose={() => setContactDrawerOpen(false)}
            onChange={(body) => onListStateChange?.(conversation, body)}
            onToggleBuyBlock={waCustomerId ? toggleBuyBlock : undefined}
            blockState={waBlockState}
            onBlock={handleWaBlock}
            onSearch={() => { setContactDrawerOpen(false); setSearchOpen(true); setSearchQuery(""); }}
            onOpenImage={(id) => { setContactDrawerOpen(false); setViewerId(id); }}
            onOpenCustomerProfile={waCustomerId ? () => {
              setContactDrawerOpen(false);
              setCustomer360Record({
                id: waCustomerId,
                name: conversation.customer,
                phone: waCustomer?.phone || conversation.phone,
                lifetime_value: waCustomer?.lifetime_value,
              });
            } : undefined}
          />
        )
      ) : (
      <ChannelContactDrawer
        isOpen={contactDrawerOpen}
        onClose={() => setContactDrawerOpen(false)}
        channel={channel}
        conversation={conversation}
        lang={lang}
        onSearch={() => { setContactDrawerOpen(false); setSearchOpen(true); setSearchQuery(""); }}
        onTheme={() => { setContactDrawerOpen(false); setThemePickerOpen(true); }}
        onListStateChange={isInstagram ? (row, body) => onListStateChange?.(row, body) : undefined}
        onOpenCustomerProfile={conversation.customerId ? () => {
          setCustomer360Record({
            id: conversation.customerId,
            name: conversation.customer,
            phone: conversation.phone || undefined,
          });
        } : undefined}
      />

      )}

      {/* Customer 360 Drawer when requested from Contact Info */}
      {customer360Record && (
        <Suspense fallback={null}><CustomerDrawer
          customer={customer360Record}
          onClose={() => setCustomer360Record(null)}
        /></Suspense>
      )}
      {viewerId && (isWhatsApp || isInstagram || isMessenger) && (
        <Suspense fallback={null}><ImageViewer gallery={galleryOf(allMessages)} startId={viewerId} lang={lang} onClose={() => setViewerId(null)} /></Suspense>
      )}
    </div>
  );
}

// Subcomponent: Message Bubble
// A failed outbound message, shown the way Zendesk / Hi Marley show one: the
// reason the send failed, in the merchant's language, with a Retry button —
// not a silent red icon. The reason is the server's own text (provider
// refusal, closed window, dead token); when it carries nothing, the generic
// "Failed to send" stands in. Rendered under the bubble on every channel.
function FailedSendRow({ m, lang, t, onRetry }) {
  const ar = lang === "ar";
  const rawReason = typeof m.error === "string" ? m.error.trim() : "";
  // The visible line is a sentence the owner can act on, never the raw
  // provider JSON the worker stored; the raw text stays in the title for
  // support, and the tick's tooltip names the same friendly reason.
  const reason = rawReason ? friendlySendError(rawReason, m.errorCode, ar) : "";
  return (
    <div data-testid="failed-send-row" className="flex justify-end">
      <div className="mt-1 flex max-w-[85%] flex-wrap items-center justify-end gap-3 px-1 text-[11px]" dir="auto">
        <span className="break-words text-[var(--wa-danger)]" title={rawReason || undefined}>
          {reason || t("inbox.messageFailed", ar ? "فشل الإرسال" : "Failed to send")}
        </span>
        {onRetry && (
          <button
            type="button"
            data-testid="retry-send"
            disabled={Boolean(m.retrying)}
            onClick={() => { void onRetry(m); }}
            className="font-medium text-primary underline disabled:cursor-not-allowed disabled:opacity-50"
          >
            {m.retrying
              ? t("inbox.retryingSend", ar ? "جارٍ إعادة الإرسال…" : "Retrying…")
              : t("inbox.retrySend", ar ? "إعادة الإرسال" : "Retry send")}
          </button>
        )}
      </div>
    </div>
  );
}

// One Messenger message. Its look follows messengerMessageShape: a photo, video or sticker stands
// on the page with no bubble, a file is a card, a removed message is a grey line, a system line is
// centred grey text, and text and audio sit in the blue or grey bubble.
function MessengerBubble({ m, messengerRow, showSeenAvatar, showIncomingAvatar, messengerTheme, th, lang, t, conversation, onReply, onOpenImage, onReact, onRetry }) {
  // Messenger's hover row offers react, reply and copy. The reaction picker is the same six emoji
  // Messenger itself offers, because the Send API refuses any other.
  const [reactOpen, setReactOpen] = useState(false);
  const [menuPoint, setMenuPoint] = useState(null);
  const out = m.side === "out";
  const group = messengerRow || { first: true, last: true, alone: true, size: 1 };
  const shape = messengerMessageShape(m);
  const ar = lang === "ar";

  if (shape === "system") {
    return (
      <div data-testid="messenger-system" dir="auto" className="my-2 px-6 text-center text-[12px] leading-snug text-[var(--ms-secondary)]">{m.text}</div>
    );
  }

  const quote = m.replyTo ? messengerQuoteText(m.replyTo, lang) : "";
  const reactions = messengerReactionSummary(m.reactions);
  const canAct = !m.unsaved && !m.deleted;
  const hoverButton = "grid h-7 w-7 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--ms-hover)] focus-visible:bg-[var(--ms-hover)] focus-visible:outline-none";
  const bare = shape === "photo" || shape === "video" || shape === "sticker" || shape === "bigEmoji";
  // F22: a stored media URL is sender-controlled. Only https: (the app's own
  // signed URLs) and blob: (local upload previews) may be rendered; a
  // javascript:/data: URL must never reach an <img>/<video>/<a>. An unsafe
  // photo/video renders a placeholder instead of a broken-or-hostile element,
  // and an unsafe file renders as plain text, never a link.
  const mediaSrc = safeMediaUrl(m.mediaUrl);
  const mediaLinkOk = isSafeMediaLink(m.mediaUrl);
  const mediaUnavailable = (
    <div data-testid="messenger-media-unavailable" dir="auto" className="rounded-[18px] bg-[var(--ms-bubble-in)] px-3 py-2 text-[13px] text-[var(--ms-secondary)]">
      {ar ? "الوسائط غير متاحة" : "Media unavailable"}
    </div>
  );
  const caption = m.mediaUrl && m.text && !String(m.text).startsWith("blob:") && shape !== "file" ? String(m.text) : "";
  // A message that is only a web address gets Messenger's preview card under the bubble. The card
  // shows the site and the address the sender wrote; no title or picture is invented for it.
  const linkParts = shape === "text" ? messengerLinkParts(m.text) : [];
  const linkOnly = linkParts.length === 1 && linkParts[0].type === "link" ? linkParts[0].value : "";

  let body;
  if (shape === "deleted") {
    body = (
      <div data-testid="messenger-deleted" dir="auto" className="rounded-[18px] border border-[var(--fb-border)] px-3 py-2 text-[14px] italic text-[var(--ms-secondary)]">
        {ar ? "تم حذف هذه الرسالة" : "This message was removed"}
      </div>
    );
  } else if (shape === "bigEmoji") {
    body = <div data-testid="messenger-big-emoji" title={m.time} className="text-[44px] leading-[1.1]" dir="auto">{String(m.text).trim()}</div>;
  } else if (shape === "photo" || shape === "sticker") {
    const open = onOpenImage && shape === "photo" && mediaSrc ? () => onOpenImage(m.id) : undefined;
    body = mediaSrc ? (
      <button type="button" data-testid={shape === "photo" ? "messenger-photo" : "messenger-sticker"} onClick={open} disabled={!open} aria-label={ar ? "فتح الصورة" : "Open photo"} className="block max-w-[260px] overflow-hidden rounded-[18px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ms-accent)]">
        <img src={mediaSrc} alt="" loading="lazy" className={cn("block h-auto max-h-[320px] w-auto max-w-full object-cover", shape === "sticker" && "max-h-[150px] object-contain")} />
      </button>
    ) : mediaUnavailable;
  } else if (shape === "video") {
    body = mediaSrc ? (
      <video data-testid="messenger-video" src={mediaSrc} controls preload="metadata" className="block max-h-[320px] max-w-[260px] rounded-[18px] bg-black" />
    ) : mediaUnavailable;
  } else if (shape === "file") {
    body = mediaLinkOk ? (
      <a data-testid="messenger-file" href={m.mediaUrl} target="_blank" rel="noreferrer" className="flex max-w-[260px] items-center gap-3 rounded-[18px] bg-[var(--ms-bubble-in)] px-3 py-2 text-[var(--ms-text)] hover:bg-[var(--ms-divider)]">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[var(--ms-divider)]"><Paperclip className="h-4 w-4 text-[var(--ms-secondary)]" /></span>
        <span dir="auto" className="min-w-0 truncate text-[14px] font-medium">{m.fileName || (ar ? "ملف" : "File")}</span>
      </a>
    ) : (
      <span data-testid="messenger-file" className="flex max-w-[260px] items-center gap-3 rounded-[18px] bg-[var(--ms-bubble-in)] px-3 py-2 text-[var(--ms-text)]">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[var(--ms-divider)]"><Paperclip className="h-4 w-4 text-[var(--ms-secondary)]" /></span>
        <span dir="auto" className="min-w-0 truncate text-[14px] font-medium">{m.fileName || (ar ? "ملف" : "File")}</span>
      </span>
    );
  } else {
    body = (
      <div
        title={m.time}
        className={cn(
          "relative max-w-full px-3 py-2 text-[15px] leading-[1.35] rounded-[18px]",
          messengerBubbleCorners({ out, first: group.first, last: group.last }),
          reactions && "mb-3"
        )}
        style={{ background: messengerBubbleBackground(messengerTheme, out), color: out ? "var(--ch-on-accent)" : th?.inText || "var(--ms-text)" }}
      >
        {shape === "audio" ? (
          <VoiceBubble m={m} out={out} time={m.time} status={m.status} checkmarks={false} />
        ) : (
          <div className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]" dir="auto">
            {messengerLinkParts(m.text).map((part, i) =>
              part.type === "link" ? (
                <a key={i} data-testid="messenger-link" href={part.value} target="_blank" rel="noreferrer" onClick={(event) => event.stopPropagation()} className="underline underline-offset-2">{part.value}</a>
              ) : (
                <React.Fragment key={i}>{part.value}</React.Fragment>
              )
            )}
            {m.ai && <Sparkles className="ms-1 inline h-3 w-3 align-baseline text-[color:var(--ch-spark)]" />}
          </div>
        )}
      </div>
    );
  }

  const badge = reactions && (
    <span data-testid="messenger-reactions" className={cn("absolute -bottom-3 flex items-center gap-0.5 rounded-full border-2 border-[var(--ms-bg)] bg-[var(--ms-hover)] px-1.5 text-[12px] leading-[18px] text-[var(--ms-text)]", out ? "end-2" : "start-2")}>
      {reactions.emojis.join("")}
      {reactions.count > 1 && <span className="text-[11px] text-[var(--ms-secondary)]">{reactions.count}</span>}
    </span>
  );

  const menuItem = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-start text-[14px] text-[var(--ms-text)] hover:bg-[var(--ms-hover)] focus-visible:bg-[var(--ms-hover)] focus-visible:outline-none";
  return (
    <div
      className={cn("flex flex-col", out ? "items-end" : "items-start", group.alone ? "mt-2" : "mt-0.5")}
      onContextMenu={canAct ? (event) => { event.preventDefault(); setReactOpen(false); setMenuPoint({ x: event.clientX, y: event.clientY }); } : undefined}
    >
      {menuPoint && (
        <ContextMenuPortal point={menuPoint} onClose={() => setMenuPoint(null)} testId="messenger-message-menu" dir={ar ? "rtl" : "ltr"} ariaLabel={ar ? "خيارات الرسالة" : "Message options"} className="inbox-menu-in w-[240px] rounded-2xl border border-[var(--ms-divider)] bg-[var(--ms-bg)] p-1.5 shadow-[0_8px_28px_var(--ch-shadow)]">
          {onReact && (
            <div role="group" aria-label={ar ? "تفاعل" : "React"} dir="ltr" className="mb-1 flex items-center justify-between border-b border-[var(--ms-divider)] px-1 pb-1.5">
              {MESSENGER_REACTIONS.map((emoji) => (
                <button key={emoji} type="button" data-testid={`messenger-menu-react-${emoji}`} aria-label={emoji} className={cn("grid h-8 w-8 place-items-center rounded-full text-[19px] leading-none hover:scale-125 hover:bg-[var(--ms-hover)] focus-visible:outline-none", m.myReaction === emoji && "bg-[var(--ms-selected)]")} onClick={() => { setMenuPoint(null); onReact(m.myReaction === emoji ? "" : emoji); }}>{emoji}</button>
              ))}
            </div>
          )}
          {onReply && <button type="button" role="menuitem" data-testid="messenger-menu-reply" className={menuItem} onClick={() => { setMenuPoint(null); onReply(m); }}><Reply className="h-4 w-4" />{ar ? "رد" : "Reply"}</button>}
          {m.text && shape !== "audio" && <button type="button" role="menuitem" data-testid="messenger-menu-copy" className={menuItem} onClick={() => { setMenuPoint(null); void navigator.clipboard?.writeText(String(m.text)); }}><Copy className="h-4 w-4" />{ar ? "نسخ" : "Copy"}</button>}
          {mediaLinkOk && <a role="menuitem" data-testid="messenger-menu-download" href={m.mediaUrl} target="_blank" rel="noreferrer" className={menuItem} onClick={() => setMenuPoint(null)}><Download className="h-4 w-4" />{ar ? "تنزيل" : "Download"}</a>}
          {out && m.status === "failed" && onRetry && <button type="button" role="menuitem" data-testid="messenger-menu-retry" className={menuItem} onClick={() => { setMenuPoint(null); onRetry(m); }}>{ar ? "إعادة الإرسال" : "Retry send"}</button>}
        </ContextMenuPortal>
      )}
      {quote && (
        <div data-testid="messenger-quote" dir="auto" className="mb-0.5 max-w-[76%] truncate rounded-[18px] bg-[var(--ms-bubble-in)] px-3 py-1.5 text-[13px] text-[var(--ms-secondary)]">{quote}</div>
      )}
      <div className={cn("group/msg flex max-w-[82%] items-end gap-1 sm:max-w-[76%]", out ? "flex-row-reverse" : "flex-row")}>
        {!out && (
          <span className="w-6 shrink-0 self-end">
            {showIncomingAvatar && <span data-testid="messenger-incoming-avatar" className="inline-flex"><ConversationAvatar conversation={conversation} className="h-6 w-6 text-[9px]" /></span>}
          </span>
        )}
        <div className={cn("relative flex min-w-0 flex-col gap-0.5", out ? "items-end" : "items-start")}>
          {body}
          {caption && (shape === "photo" || shape === "video") && (
            <div dir="auto" className="rounded-[18px] bg-[var(--ms-bubble-in)] px-3 py-2 text-[15px] text-[var(--ms-text)]">{caption}</div>
          )}
          {linkOnly && messengerLinkHost(linkOnly) && (
            <a data-testid="messenger-link-preview" href={linkOnly} target="_blank" rel="noreferrer" onClick={(event) => event.stopPropagation()} className="block w-[240px] max-w-full overflow-hidden rounded-[18px] border border-[var(--ms-divider)] bg-[var(--ms-bg)] hover:bg-[var(--ms-card-hover)]">
              <div className="px-3 py-2">
                <div className="text-[11px] uppercase tracking-wide text-[var(--ms-secondary)]" dir="ltr">{messengerLinkHost(linkOnly)}</div>
                <div className="truncate text-[13.5px] text-[var(--ms-text)]" dir="ltr">{linkOnly}</div>
              </div>
            </a>
          )}
          {badge && bare && <span className="mb-3" />}
          {badge}
        </div>
        {out && m.status === "failed" && (
          <span data-testid="messenger-failed" title={ar ? "لم يتم الإرسال" : "Not sent"} className="grid h-5 w-5 shrink-0 place-items-center self-center rounded-full bg-[var(--ms-danger)] text-[12px] font-bold leading-none text-white" role="img" aria-label={ar ? "لم يتم الإرسال" : "Not sent"}>!</span>
        )}
        {canAct && (
          <div className="relative flex shrink-0 translate-y-0.5 scale-95 items-center self-center opacity-0 transition-all duration-200 focus-within:translate-y-0 focus-within:scale-100 focus-within:opacity-100 group-hover/msg:translate-y-0 group-hover/msg:scale-100 group-hover/msg:opacity-100">
            {onReact && (
              <>
                <button type="button" data-testid="messenger-hover-react" className={hoverButton} onClick={() => setReactOpen((v) => !v)} title={ar ? "تفاعل" : "React"} aria-label={ar ? "تفاعل" : "React"} aria-haspopup="menu" aria-expanded={reactOpen}>
                  <Smile className="h-4 w-4" />
                </button>
                {reactOpen && (
                  // Messenger's own six reactions, in its order, in a white rounded card.
                  <div role="menu" data-testid="messenger-react-picker" dir="ltr" className="absolute bottom-8 z-30 flex items-center gap-0.5 rounded-full border border-[var(--ms-divider)] bg-[var(--ms-bg)] px-1.5 py-1 shadow-[0_2px_12px_var(--ch-shadow)]">
                    {MESSENGER_REACTIONS.map((emoji) => (
                      <button key={emoji} type="button" role="menuitem" data-testid={`messenger-react-${emoji}`} aria-label={emoji} className={cn("grid h-8 w-8 place-items-center rounded-full text-[19px] leading-none hover:scale-125 hover:bg-[var(--ms-hover)] focus-visible:bg-[var(--ms-hover)] focus-visible:outline-none", m.myReaction === emoji && "bg-[var(--ms-selected)]")} onClick={() => { setReactOpen(false); onReact(m.myReaction === emoji ? "" : emoji); }}>
                        {emoji}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
            {onReply && (
              <button type="button" data-testid="messenger-hover-reply" className={hoverButton} onClick={() => onReply(m)} title={ar ? "رد" : "Reply"} aria-label={ar ? "رد" : "Reply"}>
                <Reply className="h-4 w-4" />
              </button>
            )}
            {m.text && shape !== "audio" && (
              <button type="button" data-testid="messenger-hover-copy" className={hoverButton} onClick={() => { void navigator.clipboard?.writeText(String(m.text)); }} title={ar ? "نسخ" : "Copy"} aria-label={ar ? "نسخ" : "Copy"}>
                <Copy className="h-4 w-4" />
              </button>
            )}
          </div>
        )}
      </div>
      {out && m.status === "failed" && (
        <FailedSendRow m={m} lang={lang} t={t} onRetry={onRetry} />
      )}
      {showSeenAvatar && (
        <span data-testid="messenger-seen-avatar" className="mt-1 inline-flex">
          <ConversationAvatar conversation={conversation} className="h-4 w-4 text-[8px]" />
        </span>
      )}
    </div>
  );
}

function TelegramBubble({ m, th, lang, conversation, mediaUrl, isAudio, onOpenImage, onReply, onReact, onRetry }) {
  const [menuPoint, setMenuPoint] = useState(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(m.text || "");
  const [gone, setGone] = useState(false);
  const out = m.side === "out";
  const ar = lang === "ar";
  if (gone || m.deleted) return <div className={cn("flex", out ? "justify-end" : "justify-start")}><div className="rounded-xl px-3 py-2 text-[13px] italic opacity-60" style={{ background: out ? th.out : th.in, color: out ? th.outText : th.inText }}>{ar ? "تم حذف الرسالة" : "Message deleted"}</div></div>;
  const reactions = Array.isArray(m.reactions) ? m.reactions.filter(Boolean) : [];
  return (
    <div className={cn("flex", out ? "justify-end" : "justify-start")}>
      <div data-testid="telegram-bubble" onContextMenu={(e) => { e.preventDefault(); setMenuPoint({ x: e.clientX, y: e.clientY }); }} className={cn("inbox-msg-in relative max-w-[82%] rounded-xl px-3 py-2 text-[14px] leading-[1.38] shadow-[0_1px_2px_var(--ch-shadow-tg)] sm:max-w-[72%]", out ? "rounded-br-[4px]" : "rounded-bl-[4px]")} style={{ background: out ? th.out : th.in, color: out ? th.outText : th.inText }}>
        {!out && m.telegramSender && <div className="mb-0.5 text-[12.5px] font-semibold text-[var(--tg-accent)]" dir="auto">{m.telegramSender}</div>}
        {editing ? (
          <div dir={ar ? "rtl" : "ltr"}>
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={2} className="w-full min-w-[220px] rounded-lg border px-2 py-1 text-[14px] text-black" />
            <div className="mt-1 flex gap-2">
              <button type="button" data-testid="telegram-edit-save" className="rounded-full bg-[var(--tg-accent)] px-3 py-1 text-[12px] font-semibold text-white" onClick={async () => { try { await api(`/conversations/${conversation.id}/messages/${m.id}`, { method: "PATCH", body: { body: draft.trim() } }); m.text = draft.trim(); m.edited = true; setEditing(false); } catch { /* keep editing */ } }}>{ar ? "حفظ" : "Save"}</button>
              <button type="button" className="rounded-full px-3 py-1 text-[12px]" onClick={() => setEditing(false)}>{ar ? "إلغاء" : "Cancel"}</button>
            </div>
          </div>
        ) : m.telegramPoll ? (
          <div dir="auto"><div className="font-semibold">📊 {m.telegramPoll.question}</div>{(m.telegramPoll.options || []).map((o, i) => <div key={i} className="mt-1 rounded-lg bg-black/5 px-2 py-1 text-[13px]">{o}</div>)}</div>
        ) : <GenericBubbleBody m={m} out={out} lang={lang} mediaUrl={mediaUrl} isAudio={isAudio} checkColor={th.checkColor} onOpenImage={onOpenImage} />}
        {Array.isArray(m.quickReplies) && m.quickReplies.length > 0 && <div className="mt-1.5 space-y-1">{m.quickReplies.map((q, i) => <div key={i} className="rounded-lg bg-black/5 px-2 py-1 text-center text-[13px] font-medium">{q}</div>)}</div>}
        {reactions.length > 0 && <div data-testid="telegram-reactions" className="mt-1 flex gap-1">{reactions.map((r, i) => <span key={i} className="rounded-full bg-black/10 px-1.5 py-0.5 text-[12px]">{typeof r === "string" ? r : r.emoji}</span>)}</div>}
        {menuPoint && (
          <ContextMenuPortal point={menuPoint} onClose={() => setMenuPoint(null)} testId="telegram-message-menu" dir={ar ? "rtl" : "ltr"} ariaLabel={ar ? "خيارات الرسالة" : "Message options"} className="inbox-menu-in w-[240px] rounded-xl bg-[var(--tg-panel)] p-1.5 shadow-xl">
            {onReact && <div className="flex justify-between px-1 pb-1">{["❤️", "👍", "👎", "🔥", "🎉", "😁"].map((emoji) => <button key={emoji} type="button" data-testid={`telegram-react-${emoji}`} aria-label={emoji} className={cn("grid h-8 w-8 place-items-center rounded-full text-[18px] hover:scale-125 hover:bg-[var(--tg-hover)] transition-transform", m.myReaction === emoji && "bg-[var(--tg-hover)]")} onClick={() => { setMenuPoint(null); onReact(m.myReaction === emoji ? "" : emoji); }}>{emoji}</button>)}</div>}
            {onReply && <button type="button" role="menuitem" className="flex w-full rounded-lg px-3 py-2 text-start text-[14px] hover:bg-[var(--tg-hover)]" onClick={() => { setMenuPoint(null); onReply(m); }}>{ar ? "رد" : "Reply"}</button>}
            <button type="button" role="menuitem" className="flex w-full rounded-lg px-3 py-2 text-start text-[14px] hover:bg-[var(--tg-hover)]" onClick={() => { setMenuPoint(null); void navigator.clipboard?.writeText(m.text || ""); }}>{ar ? "نسخ" : "Copy"}</button>
            {out && !m.unsaved && <button type="button" role="menuitem" data-testid="telegram-edit" className="flex w-full rounded-lg px-3 py-2 text-start text-[14px] hover:bg-[var(--tg-hover)]" onClick={() => { setMenuPoint(null); setDraft(m.text || ""); setEditing(true); }}>{ar ? "تعديل" : "Edit"}</button>}
            {out && !m.unsaved && <button type="button" role="menuitem" data-testid="telegram-delete" className="flex w-full rounded-lg px-3 py-2 text-start text-[14px] text-red-600 hover:bg-[var(--tg-hover)]" onClick={async () => { setMenuPoint(null); try { await api(`/conversations/${conversation.id}/messages/${m.id}`, { method: "DELETE" }); setGone(true); } catch { /* stays */ } }}>{ar ? "حذف" : "Delete"}</button>}
            {m.status === "failed" && onRetry && <button type="button" role="menuitem" className="flex w-full rounded-lg px-3 py-2 text-start text-[14px] hover:bg-[var(--tg-hover)]" onClick={() => { setMenuPoint(null); void onRetry(m); }}>{ar ? "إعادة الإرسال" : "Retry"}</button>}
          </ContextMenuPortal>
        )}
      </div>
    </div>
  );
}

function Bubble({ m, showSeen = false, showSent = false, messengerRow = null, instagramRow = null, showSeenAvatar = false, messengerTheme = null, isApp: _isApp, isWhatsApp, isInstagram: _isInstagram, isMessenger, isTelegram, lang: _lang, t, th, conversation: _conversation, showIncomingAvatar: _showIncomingAvatar, onReply, onReact, onRetry, onOpenImage }) {
  const out = m.side === "out";
  const isAudio = m.mediaType === "audio" || String(m.text || "").startsWith("🎤");
  // F22: same allowlist as the Messenger branch — an unsafe stored URL
  // renders as no media at all (the truthiness guards below already do
  // that when mediaUrl is null).
  const mediaUrl = safeMediaUrl(m.mediaUrl);

  if (isWhatsApp) {
    if (m.call) {
      // A call sits in the thread as WhatsApp's own call bubble on the
      // caller's side, never as a centred system pill.
      return (
        <WhatsAppBubble m={m} th={th} lang={_lang}>
          <div>
            <CallBody call={m.call} lang={_lang} />
            <div className="mt-0.5 flex items-center justify-end gap-1 text-[11px] text-[var(--wa-text-secondary)]" dir="ltr">
              <span>{m.time}</span>
            </div>
          </div>
        </WhatsAppBubble>
      );
    }
    if (m.senderType === "system") {
      return (
        <div className="flex justify-center py-1">
          <div className="max-w-[85%] rounded-lg bg-[var(--ch-pill)] px-3 py-2 text-center text-[12px] leading-snug text-[var(--wa-text-icon)] shadow-[0_1px_0.5px_var(--ch-shadow-soft)]">
            <span>{m.text}</span>
            {m.time && <span className="ms-1.5 whitespace-nowrap text-[10px] text-[var(--wa-text-faint)]" dir="ltr">{m.time}</span>}
          </div>
        </div>
      );
    }

    // Each kind of message looks like it does in WhatsApp. The bubble frame,
    // quote, deleted state, reactions and the delivery mark come from
    // WhatsAppBubble; the voice player is the existing one.
    const kind = messageKind(m);
    const caption = displayBody(m);
    const time = (
      <div className="mt-1 flex items-center justify-end gap-1 text-[11px] text-[var(--wa-text-secondary)]" dir="ltr">
        <span>{m.time}</span>
        <MessageSource m={m} lang={_lang} />
        {out && <MessageStatus status={m.status} lang={_lang} error={m.error || null} errorCode={m.errorCode ?? null} />}
      </div>
    );
    const metaFloat = (
      <span className="float-end ms-3 mt-1.5 inline-flex translate-y-1 items-center gap-1 whitespace-nowrap align-bottom text-[11px] leading-none text-[var(--wa-text-secondary)]" dir="ltr">
        <span>{m.time}</span>
        <MessageSource m={m} lang={_lang} />
        {out && <MessageStatus status={m.status} lang={_lang} error={m.error || null} errorCode={m.errorCode ?? null} />}
      </span>
    );
    const withCaption = (body, text = caption, overlay = false) => {
      const hasText = Boolean(text && !text.startsWith("blob:"));
      if (!hasText && overlay) {
        return (
          <div className="relative">
            {body}
            <span className="pointer-events-none absolute bottom-1.5 end-2 inline-flex items-center gap-1 text-[11px] leading-none text-white [text-shadow:0_1px_2px_rgba(0,0,0,0.7)]" dir="ltr">
              <span>{m.time}</span>
              {out && <MessageStatus status={m.status} lang={_lang} error={m.error || null} errorCode={m.errorCode ?? null} />}
            </span>
          </div>
        );
      }
      return (
        <div>
          {body}
          {hasText ? (
            <div dir="auto" className="whitespace-pre-wrap break-words px-[6px] pb-[2px] pt-[6px] [overflow-wrap:anywhere]">
              {text}
              {metaFloat}
            </div>
          ) : (
            <div className="px-[6px] pb-[2px] pt-1">{time}</div>
          )}
        </div>
      );
    };
    let media = null;
    if (kind === "voice") {
      media = <VoiceBubble m={m} out={out} time={m.time} status={m.status} checkmarks={th.checkmarks} isWhatsApp />;
    } else if (kind === "image" && mediaUrl) {
      media = withCaption(<PhotoBody src={mediaUrl} caption={caption} lang={_lang} onOpen={onOpenImage && !m.deleted ? () => onOpenImage(m.id) : undefined} />, caption, true);
    } else if (kind === "sticker" && mediaUrl) {
      media = <div>{<StickerBody src={mediaUrl} lang={_lang} />}{time}</div>;
    } else if (kind === "video" && mediaUrl) {
      media = withCaption(<VideoBody src={mediaUrl} caption={caption} lang={_lang} />, caption, true);
    } else if (kind === "document") {
      // The server's file name wins; for older messages a bare file name in the
      // text is the label and any other text is the caption.
      const isName = !m.fileName && looksLikeFileName(caption);
      media = withCaption(<DocumentBody src={mediaUrl} label={m.fileName || (isName ? caption : "")} lang={_lang} out={out} />, isName ? "" : caption);
    } else if (kind === "location") {
      media = withCaption(<LocationBody body={m.text} lang={_lang} structured={m.structured} />, "");
    } else if (kind === "contact") {
      media = withCaption(<ContactBody body={m.text} lang={_lang} structured={m.structured} />, "");
    } else if (kind === "interactive") {
      media = withCaption(<InteractiveBody message={m.interactive} lang={_lang} />, "");
    } else if (kind === "order") {
      media = withCaption(<OrderBody order={m.order} lang={_lang} />, "");
    } else if (kind === "buttons" || kind === "list") {
      media = withCaption(<ChoiceBody body={m.text} kind={kind} lang={_lang} />, "");
    } else if (kind === "unsupported") {
      media = withCaption(<UnsupportedBody lang={_lang} />, "");
    }
    return <WhatsAppBubble
        m={m}
        th={th}
        lang={_lang}
        mine={m.myReaction || ""}
        onReply={onReply}
        onCopy={(msg) => { void navigator.clipboard?.writeText(msg.text || ""); }}
        onRetry={m.status === "failed" && onRetry ? () => { void onRetry(m); } : undefined}
        onDownload={mediaUrl ? () => { const a = document.createElement("a"); a.href = mediaUrl; a.download = m.fileName || ""; a.rel = "noopener"; a.click(); } : undefined}
        onReact={onReact && !m.unsaved ? (emoji) => { void onReact(_conversation.id, m.id, emoji, m.myReaction || ""); } : undefined}
        media={["image", "video", "document"].includes(kind)}
      >{media}</WhatsAppBubble>;
  }

  if (_isInstagram) {
    return <InstagramBubble m={m} th={th} lang={_lang} group={instagramRow} peerName={_conversation?.customer || ""} peerAvatarUrl={_conversation?.avatarUrl || ""} peerInitials={_conversation?.initials || ""} showSeen={showSeen} showSent={showSent} onOpenImage={onOpenImage} onReply={onReply && !m.unsaved ? onReply : undefined} onReact={onReact && !m.unsaved ? (emoji) => { void onReact(_conversation.id, m.id, emoji, m.myReaction || ""); } : undefined} />;
  }

  if (isTelegram) {
    return <TelegramBubble m={m} th={th} lang={_lang} conversation={_conversation} mediaUrl={mediaUrl} isAudio={isAudio} onOpenImage={onOpenImage} onReply={onReply} onReact={onReact && !m.unsaved ? (emoji) => { void onReact(_conversation.id, m.id, emoji, m.myReaction || ""); } : undefined} onRetry={onRetry} />;
  }

  // Messenger: a gradient bubble, 18px corners that square to 4px where two bubbles of the same
  // group meet, the time alone (no ticks), and the reader's avatar under the last bubble they read.
  if (isMessenger) {
    return <MessengerBubble m={m} messengerRow={messengerRow} showSeenAvatar={showSeenAvatar} showIncomingAvatar={_showIncomingAvatar} messengerTheme={messengerTheme} th={th} lang={_lang} t={t} conversation={_conversation} onReply={onReply} onOpenImage={onOpenImage} onReact={onReact && !m.unsaved ? (emoji) => { void onReact(_conversation.id, m.id, emoji, m.myReaction || ""); } : undefined} onRetry={onRetry} />;
  }


  // Web Chat (and any channel without its own bubble): same shared body.
  return (
    <div className={cn("flex", out ? "justify-end" : "justify-start")}>
      <div
        className={cn("max-w-[82%] rounded-[18px] px-3.5 py-2 text-[14px] leading-[1.45] sm:max-w-[76%]", out ? "rounded-br-sm" : "rounded-bl-sm")}
        style={{ background: out ? th?.out || "hsl(var(--primary))" : th?.in || "hsl(var(--surface))", color: out ? th?.outText || "hsl(var(--primary-foreground))" : th?.inText || "inherit" }}
      >
        <GenericBubbleBody m={m} out={out} lang={_lang} mediaUrl={mediaUrl} isAudio={isAudio} onOpenImage={onOpenImage} />
      </div>
    </div>
  );
}

// Voice Note Player inside message bubble
/** Format seconds as m:ss — the length the audio element actually reports. */
export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/**
 * A voice note, played for real.
 *
 * This used to be a decoration: a toggle that flipped an icon, a hardcoded "0:14" and a wave that
 * lit up by index. The audio was never fetched, so a customer's voice note — the most common
 * message on a coexistence number — could not be heard at all.
 *
 * Now it is an <audio> element over the message's real media URL: play/pause, the real duration,
 * a progress bar bound to playback, and an explicit state when the file cannot be loaded (an
 * expired provider link is common) instead of a bubble that looks playable and does nothing.
 */
export function VoiceBubble({ m, out, time, status, checkmarks, isWhatsApp = false, checkColor: _checkColor }) {
  const audioRef = React.useRef(null);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  const [position, setPosition] = useState(0);
  const [failed, setFailed] = useState(false);
  // F22: an unsafe stored voice URL must never reach the <audio> element.
  const src = safeMediaUrl(m.mediaUrl) || "";

  const toggle = () => {
    const audio = audioRef.current;
    if (!audio || failed) return;
    if (audio.paused) {
      // play() rejects when the browser blocks it or the source is gone; either way the bubble
      // must stop pretending it is playing.
      audio.play().then(() => setPlaying(true)).catch(() => setFailed(true));
    } else {
      audio.pause();
      setPlaying(false);
    }
  };

  const seek = (event) => {
    const audio = audioRef.current;
    if (!audio || !duration) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    audio.currentTime = ratio * duration;
    setPosition(audio.currentTime);
  };

  const ratio = duration ? Math.min(1, position / duration) : 0;
  const shown = failed
    ? (isWhatsApp ? "تعذر تشغيل الرسالة الصوتية" : "This voice note could not be loaded")
    : playing || position
      ? formatDuration(position)
      : formatDuration(duration) || m.duration || "0:00";

  return (
    <div className="flex items-center gap-3 py-1 min-w-[210px] sm:min-w-[250px]">
      {src && (
        <audio
          ref={audioRef}
          src={src}
          preload="metadata"
          data-testid="voice-audio"
          onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || 0)}
          onTimeUpdate={(event) => setPosition(event.currentTarget.currentTime || 0)}
          onEnded={() => {
            setPlaying(false);
            setPosition(0);
          }}
          onError={() => {
            setFailed(true);
            setPlaying(false);
          }}
          className="hidden"
        />
      )}
      <button
        type="button"
        onClick={toggle}
        disabled={!src || failed}
        aria-label={playing ? "Pause voice note" : "Play voice note"}
        data-testid="voice-toggle"
        className={cn(
          "h-10 w-10 rounded-full flex items-center justify-center shrink-0 transition-transform hover:scale-105",
          (!src || failed) && "opacity-50",
          isWhatsApp
            ? "text-[color:var(--wa-text-icon)]"
            : out
            ? "bg-primary-foreground text-primary"
            : "bg-primary text-primary-foreground"
        )}
      >
        {playing ? <Pause className="h-6 w-6" /> : <Play className="h-7 w-7 fill-current ml-0.5" />}
      </button>

      <div className="flex-1 space-y-1">
        {/* The wave is the progress bar: bars fill up to where playback actually is. */}
        <div
          className="relative flex items-center gap-[2px] h-6 cursor-pointer"
          onClick={seek}
          data-testid="voice-progress"
          role="presentation"
        >
          {[8, 14, 18, 12, 22, 16, 20, 10, 14, 18, 12, 16, 20, 14, 10, 18, 14, 12, 8].map((h, i, all) => (
            <span
              key={i}
              className={cn(
                "w-[3px] shrink-0 rounded-full transition-colors",
                i / all.length <= ratio
                  ? isWhatsApp ? "bg-[var(--wa-text-faint)]" : out ? "bg-primary-foreground" : "bg-primary"
                  : isWhatsApp ? "bg-[var(--wa-text-faint)]/45" : out ? "bg-primary-foreground/40" : "bg-foreground/30"
              )}
              style={{ height: `${h}px` }}
            />
          ))}
          {isWhatsApp && (
            <span aria-hidden="true" className="absolute top-1/2 h-3 w-3 -translate-y-1/2 rounded-full bg-[var(--wa-green)] shadow-[0_1px_2px_rgba(11,20,26,0.3)]" style={{ insetInlineStart: `calc(${Math.min(100, ratio * 100)}% - 6px)` }} />
          )}
        </div>
        <div className="flex items-center justify-between text-[11px] text-[color:var(--wa-text-secondary)] tabular-nums">
          <span data-testid="voice-duration" dir={failed ? "auto" : "ltr"}>{shown}</span>
          <span dir="ltr" className="flex items-center gap-1">
            <span>{time}</span>
            {out && checkmarks && (
              status === "read"
                ? <CheckCheck className="h-3 w-3 text-[var(--wa-ticks-read)]" />
                : <Check className="h-3 w-3" />
            )}
          </span>
        </div>
      </div>
    </div>
  );
}
function getMessageDayKey(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

export function formatWhatsAppDay(iso, lang, _t) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = (today.getTime() - target.getTime()) / 86400000;
  if (diff === 0) return lang === "ar" ? "اليوم" : "Today";
  if (diff === 1) return lang === "ar" ? "أمس" : "Yesterday";
  // WhatsApp Web: a weekday name for the last week, then a plain dd/mm/yyyy.
  if (diff > 1 && diff < 7) return date.toLocaleDateString(lang === "ar" ? "ar-EG" : "en-US", { weekday: "long" });
  const dd = String(date.getDate()).padStart(2, "0");
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  return `${dd}/${mm}/${date.getFullYear()}`;
}

// B-10: every channel composer is a growing textarea — a long Arabic
// message stays visible, Shift+Enter breaks the line, Enter sends.
function AutoTextarea({ value, onChange, onSubmit, dir, placeholder, ariaLabel, disabled, className }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 120)}px`;
  }, [value]);
  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      dir={dir}
      onKeyDown={(event) => {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          onSubmit?.();
        }
      }}
      placeholder={placeholder}
      aria-label={ariaLabel}
      disabled={disabled}
      style={{ scrollbarWidth: "none" }}
      className={cn("no-scrollbar max-h-[120px] resize-none overflow-y-auto", className)}
    />
  );
}

// B-14: the header subtitle is operational context from real fields —
// status, assignment, SLA clock, handle/phone — never a channel cliché
// ("bot" for every Telegram customer, B-01).
function headerContextLine(conversation, channel, lang, t, assignees = [], currentUserId = null) {
  const ar = lang === "ar";
  const parts = [];
  if (conversation.handle) parts.push(conversation.handle);
  else if (conversation.phone) parts.push(conversation.phone);
  parts.push(t(`inbox.status.${conversation.status}`, conversation.status));
  parts.push(assigneeLabel(assignees, conversation.assigneeUserId, currentUserId, lang));
  if (conversation.slaMinutesRemaining != null && conversation.slaStatus !== "resolved") {
    const minutes = conversation.slaMinutesRemaining;
    parts.push(
      minutes < 0
        ? (ar ? `تجاوزت مهلة الرد بـ${Math.abs(minutes)} د` : `SLA breached by ${Math.abs(minutes)}m`)
        : (ar ? `مهلة الرد: ${minutes} د` : `Reply SLA: ${minutes}m`),
    );
  }
  if (!parts.length) return channel.name;
  return parts.join(" · ");
}

// B-11: Telegram/WebChat bubbles render the same message kinds WhatsApp
// does — photo/video/file/location/contact/order, deleted, edited, quote,
// reactions — and the REAL delivery status (queued/failed never show ✓✓).
function GenericBubbleBody({ m, out, lang, mediaUrl, isAudio, checkColor, onOpenImage }) {
  const ar = lang === "ar";
  const kind = messageKind(m);
  const caption = displayBody(m);
  const statusMark = out ? (
    m.status === "failed" ? (
      <span className="font-semibold text-[var(--wa-danger)]">{ar ? "فشل" : "Failed"}</span>
    ) : m.status === "queued" || m.status === "sending" ? (
      <span>{ar ? "جارٍ الإرسال…" : "Sending…"}</span>
    ) : m.status === "read" ? (
      <CheckCheck className="h-3 w-3" style={{ color: checkColor || "currentColor" }} aria-label={ar ? "تمت القراءة" : "Read"} />
    ) : (
      <Check className="h-3 w-3" style={{ color: checkColor || "currentColor" }} aria-label={ar ? "تم الإرسال" : "Sent"} />
    )
  ) : null;
  const meta = (
    <span className="mt-1 flex items-center justify-end gap-1 text-[10px] leading-none opacity-70" dir="ltr">
      {m.edited && !m.deleted && <span dir="auto">{ar ? "تم التعديل" : "Edited"}</span>}
      <span>{m.time}</span>
      {statusMark}
      {m.ai && <Sparkles className="h-3 w-3" aria-label={ar ? "رد الذكاء" : "AI reply"} />}
    </span>
  );
  if (m.deleted) {
    return (
      <div>
        <div className="italic opacity-70" dir="auto">{ar ? "تم حذف هذه الرسالة" : "This message was deleted"}</div>
        {meta}
      </div>
    );
  }
  let body = null;
  if (isAudio) {
    body = <VoiceBubble m={m} out={out} time={m.time} status={m.status} checkmarks={false} />;
  } else if (kind === "image" && mediaUrl) {
    body = <PhotoBody src={mediaUrl} caption={caption} lang={lang} onOpen={onOpenImage ? () => onOpenImage(m.id) : undefined} />;
  } else if (kind === "sticker" && mediaUrl) {
    body = <StickerBody src={mediaUrl} lang={lang} />;
  } else if (kind === "video" && mediaUrl) {
    body = <VideoBody src={mediaUrl} caption={caption} lang={lang} />;
  } else if (kind === "document") {
    const isName = !m.fileName && looksLikeFileName(caption);
    body = <DocumentBody src={mediaUrl} label={m.fileName || (isName ? caption : "")} lang={lang} out={out} />;
  } else if (kind === "location") {
    body = <LocationBody body={m.text} lang={lang} structured={m.structured} />;
  } else if (kind === "contact") {
    body = <ContactBody body={m.text} lang={lang} structured={m.structured} />;
  } else if (kind === "interactive") {
    body = <InteractiveBody message={m.interactive} lang={lang} />;
  } else if (kind === "order") {
    body = <OrderBody order={m.order} lang={lang} />;
  } else if (kind === "buttons" || kind === "list") {
    body = <ChoiceBody body={m.text} kind={kind} lang={lang} />;
  } else if (kind === "unsupported" || (!caption && kind !== "text")) {
    body = <UnsupportedBody lang={lang} />;
  }
  const showCaption = body && caption && !["location", "contact", "interactive", "order", "buttons", "list", "unsupported"].includes(kind)
    && !(kind === "document" && !m.fileName && looksLikeFileName(caption));
  return (
    <div className="space-y-4">
      {m.replyTo?.available && (
        <div className="rounded-md border-s-2 border-current/40 bg-black/5 px-2 py-1 text-[12px] opacity-80" dir="auto">
          {m.replyTo.body || (ar ? "رسالة سابقة" : "Earlier message")}
        </div>
      )}
      {body}
      {showCaption && <div dir="auto" className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{caption}</div>}
      {!body && <div dir="auto" className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{caption}</div>}
      {Array.isArray(m.reactions) && m.reactions.length > 0 && (
        <div className="flex gap-1 text-[12px]" aria-label={ar ? "التفاعلات" : "Reactions"}>
          {m.reactions.map((reaction, index) => (
            <span key={index}>{typeof reaction === "string" ? reaction : reaction.emoji || ""}</span>
          ))}
        </div>
      )}
      {meta}
    </div>
  );
}
