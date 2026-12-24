/** مساعد المبيعات — محادثة تحليلية مستمرة مع وكيل sales_intelligence.
 *  كل سؤال = تحليل كامل بأدوات حقيقية (مفيش أرقام من محتوى النموذج)؛
 *  الرد بيرجع بلوكات مغلقة الخادم-البناء. بيانات الحوار محفوظة على السيرفر.
 *  الواجهة بنفس لغة الداشبورد: كروت كاملة الحواف، أفاتار FIHRIST، وحالة
 *  فراغ hero بدل شاشة فاضية. */

import React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import Logo from "@/components/dashboard/Logo";
import Composer from "@/components/salesAssistant/Composer";
import { sendErrorMessageKey } from "@/lib/assistantSendError";
import { memoryUpdatedOf } from "@/lib/agentSettings";
import { useVoice } from "@/voice/VoiceProvider";
import MessageList, { unsavedLiveLines } from "@/components/salesAssistant/MessageList";
import PlanApprovalInbox from "@/components/salesAssistant/approval/PlanApprovalInbox";
import DraftReviewQueue from "@/components/salesAssistant/draftReview/DraftReviewQueue";
import ThreadListPanel from "@/components/salesAssistant/ThreadListPanel";
import {
  SIDEBAR_MAX,
  SIDEBAR_MIN,
  readSaved,
  widthFromDrag,
  widthFromKey,
  writeSaved,
} from "@/components/salesAssistant/sidebarSize";
import {
  ANSWER_TIMEOUT_MS,
  sentQuestionIsAnswered,
  pollInterval,
  questionAlreadyListed,
} from "@/components/salesAssistant/progressSteps";
import { api } from "@/lib/api";
import { streamSalesChatMessage } from "@/lib/salesChatStream";
import { useI18n, useT } from "@/lib/i18n";
import { createTurnKeys } from "@/components/salesAssistant/turnKeys";
import useDrawerFocus from "@/lib/useDrawerFocus";
import { busyThread, clearOutgoingFor } from "@/components/salesAssistant/pendingTurn";

/** مفاتيح الكاش دقيقة عشان الإبطال يستهدف مفتاح واحد — لا prefix invalidation
 *  (الدرس: صفحة اتحطّت لأن invalidate لاحق مفاتيح ماينتميش ليها). */
const threadsKey = (params) => ["sales-chat", "threads", params ?? {}];
const messagesKey = (id) => ["sales-chat", "thread", id, "messages"];

const EXAMPLES_AR = [
  "قارن مبيعات هذا الشهر بالشهر الماضي.",
  "ما أفضل المنتجات مبيعاً هذا الشهر؟",
  "كيف أداء القنوات؟",
  "ماذا حدث في المرتجعات؟",
  "أداء الشحن والفروع",
  "المنتجات التي أوشك مخزونها على النفاد",
];
const EXAMPLES_EN = [
  "Compare this month's sales to last month.",
  "Best selling products this month?",
  "How are the channels performing?",
  "What about the returns?",
  "Shipping and branches performance",
  "Products about to run out of stock",
];

const EXAMPLE_ICONS = [BarChart3, Sparkles, MessageSquareText, Sparkles, BarChart3, BarChart3];

export default function SalesAssistant() {
  const t = useT();
  const { lang } = useI18n();
  // The side the list sits on follows the page's real layout direction (the product keeps it LTR
  // in both languages), not the language, so the drag always matches what is on screen.
  const dir = typeof document !== "undefined" && document.documentElement.dir === "rtl" ? "rtl" : "ltr";

  // The chat list can be folded away and dragged wider or narrower (large screens). What the owner
  // chose is kept in this browser, so it is the same the next time the page opens.
  const [sidebar, setSidebar] = React.useState(() => readSaved(globalThis.localStorage));
  const [dragging, setDragging] = React.useState(false);
  const dragRef = React.useRef(null);
  const changeSidebar = (patch) =>
    setSidebar((prev) => {
      const next = { ...prev, ...patch };
      writeSaved(globalThis.localStorage, next);
      return next;
    });
  const onHandleDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return; // the main button only
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragRef.current = { startX: e.clientX, startWidth: sidebar.width };
    setDragging(true);
  };
  const onHandleMove = (e) => {
    const d = dragRef.current;
    if (!d) return;
    setSidebar((prev) => ({ ...prev, width: widthFromDrag({ ...d, currentX: e.clientX, dir }) }));
  };
  const onHandleUp = (e) => {
    if (!dragRef.current) return;
    dragRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setDragging(false);
    setSidebar((prev) => {
      writeSaved(globalThis.localStorage, prev);
      return prev;
    });
  };
  const onHandleKey = (e) => {
    const w = widthFromKey({ width: sidebar.width, key: e.key, dir });
    if (w === null) return;
    e.preventDefault();
    changeSidebar({ width: w });
  };
  const isAr = lang === "ar";
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = React.useState(null);
  const [search, setSearch] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  React.useEffect(() => {
    const id = setTimeout(() => setDebouncedSearch(search), 300);
    return () => clearTimeout(id);
  }, [search]);
  const [includeArchived, setIncludeArchived] = React.useState(false);
  const [drafts, setDrafts] = React.useState({});
  const [panelOpen, setPanelOpen] = React.useState(false);
  const [isDesktop, setIsDesktop] = React.useState(() => typeof window === "undefined" || window.innerWidth >= 1024);
  React.useEffect(() => {
    const onResize = () => setIsDesktop(window.innerWidth >= 1024);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const scrollRef = React.useRef(null);
  const threadsDrawerRef = useDrawerFocus({
    open: panelOpen && !isDesktop,
    onClose: () => setPanelOpen(false),
  });
  // The voice call lives in the app-level provider, not on this page: the chat
  // only registers what to do when a call ends (re-read the thread, so the
  // transcript the server wrote during the call appears) and when a call opens
  // a thread of its own (adopt it here instead of hiding the transcript).
  const voice = useVoice();
  const activeIdRef = React.useRef(null);
  activeIdRef.current = activeId;
  // Lines of a finished call the server never saved: the provider keeps the
  // transcript after the call ends, and the re-fetch after the call is what
  // proves which lines landed. Until a line appears in the thread it stays on
  // screen marked "not saved" instead of vanishing with the call.
  const [endedTranscript, setEndedTranscript] = React.useState(null);
  const callingRef = React.useRef(false);
  React.useEffect(() => {
    if (voice.calling) {
      callingRef.current = true;
      setEndedTranscript(null);
    } else if (callingRef.current) {
      callingRef.current = false;
      if (voice.transcript.length > 0) {
        setEndedTranscript({ threadId: voice.callThreadId, lines: voice.transcript });
      }
    }
  }, [voice.calling, voice.transcript, voice.callThreadId]);
  React.useEffect(() => {
    voice.setChatHooks({
      onCallEnd: () => {
        const id = activeIdRef.current;
        if (id) queryClient.invalidateQueries({ queryKey: messagesKey(id), exact: true });
      },
      onThread: (openedThreadId) => {
        setActiveId(openedThreadId);
        queryClient.invalidateQueries({ queryKey: messagesKey(openedThreadId), exact: true });
        queryClient.invalidateQueries({ queryKey: ["sales-chat", "threads"] });
      },
    });
  }, [voice, queryClient]);

  const threadsQuery = useQuery({
    queryKey: threadsKey({ search: debouncedSearch, includeArchived }),
    queryFn: () => {
      const params = new URLSearchParams();
      if (debouncedSearch.trim()) params.set("search", debouncedSearch.trim());
      if (includeArchived) params.set("include_archived", "true");
      const qs = params.toString();
      return api(`/ai/sales-chat/threads${qs ? `?${qs}` : ""}`);
    },
  });

  const invalidateThread = (id) => {
    queryClient.invalidateQueries({ queryKey: messagesKey(id), exact: true });
    queryClient.invalidateQueries({ queryKey: ["sales-chat", "threads"], exact: false });
  };

  // what the owner just asked, shown at once while the server works; and the last send error
  const [outgoing, setOutgoing] = React.useState(null);
  const [sendError, setSendError] = React.useState(null); // سبب الفشل نفسه، مش true/false
  // "Memory updated" notices the chat turns carried, keyed by message id: the
  // re-fetched list may not carry them, so the page keeps what the turn answered.
  const [memoryNotices, setMemoryNotices] = React.useState({});
  // النص اللي بيتكتب دلوقتي. مش مسودة محفوظة: إطار done بيستبدله بالنص المخزّن، والفشل
  // بيرجّعه null عشان المؤشر يرجع مكانه بدل ما سطر ناقص يفضل على الشاشة.
  const [streamingText, setStreamingText] = React.useState(null);
  // Stop-generation: the in-flight turn's AbortController, keyed by the
  // thread it belongs to so Stop in one conversation can never abort a
  // turn running in another. Aborting stops the WAIT (and the stream);
  // the server deliberately finishes a paid turn it already started
  // (routers/sales.py), so the notice says the answer may still land —
  // never a fake "cancelled on the server".
  const turnAbortRef = React.useRef(null);
  const [stoppedThreadId, setStoppedThreadId] = React.useState(null);
  const stopTurn = () => {
    const current = turnAbortRef.current;
    if (current && current.threadId === activeIdRef.current) current.controller.abort();
  };
  const isAbort = (err) => err?.name === "AbortError";

  // مفاتيح الإرسال: مفتاح واحد لكل سؤال لحد ما يترد عليه.
  const turnKeysRef = React.useRef(null);
  if (!turnKeysRef.current) turnKeysRef.current = createTurnKeys();

  const createThread = useMutation({
    mutationFn: (payload) => api("/ai/sales-chat/threads", { method: "POST", body: payload }),
    onSuccess: (thread) => {
      queryClient.invalidateQueries({ queryKey: ["sales-chat", "threads"], exact: false });
      setActiveId(thread.id);
      setPanelOpen(false);
    },
  });

  const sendTurn = useMutation({
    mutationFn: async ({ id, content, idempotency_key, photo_id }) => {
      setStreamingText("");
      const controller = new AbortController();
      turnAbortRef.current = { controller, threadId: id };
      try {
        const out = await streamSalesChatMessage({
          threadId: id,
          content,
          idempotencyKey: idempotency_key,
          photoId: photo_id,
          currentPath: window.location.pathname,
          signal: controller.signal,
          onDelta: (fragment) => setStreamingText((cur) => (cur ?? "") + fragment),
          onDone: (message) => setStreamingText(message?.content ?? null),
        });
        if (out.streamed) {
          if (!out.message) {
            // السبب اللي السيرفر بعته (كود + حالة + جملة عربية) لازم يوصل لبانر الخطأ
            // زي المسار العادي، مش يتحول لكلمة عامة: 429 «الميزانية» مش زي 409 «الدور فشل».
            const failure = out.failure ?? {};
            throw Object.assign(new Error(failure.message || "stream_ended_without_an_answer"), {
              code: failure.code,
              status: failure.status,
              message: failure.message,
            });
          }
          return out.message;
        }
        // بروكسي بلع الستريم: نفس السؤال يروح للمسار العادي بدل ما الشاشة تفضل معلّقة.
        return await api(`/ai/sales-chat/threads/${id}/messages`, {
          method: "POST",
          body: { content, idempotency_key, ...(photo_id ? { photo_id } : {}), current_path: window.location.pathname },
          timeoutMs: ANSWER_TIMEOUT_MS,
          signal: controller.signal,
        });
      } finally {
        if (turnAbortRef.current?.controller === controller) turnAbortRef.current = null;
        setStreamingText(null);
      }
    },
    onSuccess: (data, vars) => {
      // الشاشة بتمسح سطرها بس: لو فيه سؤال تاني معلّق في ثريد تاني، سطره يفضل مكانه.
      setOutgoing((cur) => clearOutgoingFor(cur, vars.id));
      turnKeysRef.current.release({ threadId: vars.id, content: vars.content });
      const saved = memoryUpdatedOf(data);
      if (data?.id && saved.length > 0) {
        setMemoryNotices((cur) => ({ ...cur, [data.id]: saved }));
      }
      invalidateThread(vars.id);
    },
    onError: (err, vars) => {
      if (isAbort(err)) {
        // The owner pressed Stop: not a failure. The question is already
        // stored server-side, so no draft comes back and no error banner
        // shows; the turn key is KEPT, so re-asking the same words
        // replays that turn instead of paying for a second one.
        setOutgoing((cur) => clearOutgoingFor(cur, vars.id));
        setStoppedThreadId(vars.id);
        invalidateThread(vars.id);
        return;
      }
      // the server refused: give the text back and say so, never swallow the question.
      // السبب الحقيقي بيسيب معانا: 409 معناها الدور فشل عندنا، مش إن نت المستخدم واقع.
      setOutgoing((cur) => clearOutgoingFor(cur, vars.id));
      setSendError(err ?? {});
      setDrafts((d) => ({ ...d, [vars.id ?? "new"]: vars.content, ...(vars.fromNew ? { new: vars.content } : {}) }));
      invalidateThread(vars.id);
    },
  });

  // مين يعمل دلوقتي: الطلب المعلّق بيخص ثريد واحد. مؤشر التفكير والكومبوزر بيتقفلوا في الثريد ده
  // بس — أقدم من ذلك سؤال في محادثة كان بيجمّد المحادثة المفتوحة ويوري فيها "بيفكر" وهي مش بتفكر.
  const retryTurn = useMutation({
    // A retry IS a turn: it can take as long as a send. The default 20s
    // request timeout aborted it client-side while the server kept working,
    // and with no pending state and no error banner the button looked like
    // a no-op (live 2026-12-08). Same budget as a send, visible pending,
    // and a failure lands in the same banner a failed send uses.
    mutationFn: async ({ threadId, messageId }) => {
      const controller = new AbortController();
      turnAbortRef.current = { controller, threadId };
      try {
        return await api(`/ai/sales-chat/threads/${threadId}/messages/${messageId}/retry`, {
          method: "POST",
          timeoutMs: ANSWER_TIMEOUT_MS,
          signal: controller.signal,
        });
      } finally {
        if (turnAbortRef.current?.controller === controller) turnAbortRef.current = null;
      }
    },
    onMutate: () => setSendError(null),
    onSuccess: (_data, vars) => invalidateThread(vars.threadId),
    onError: (err, vars) => {
      if (isAbort(err)) {
        setStoppedThreadId(vars.threadId);
        invalidateThread(vars.threadId);
        return;
      }
      setSendError(err ?? {});
      invalidateThread(vars.threadId);
    },
  });


  const creatingThread = createThread.isPending;
  const pendingThreadId = sendTurn.isPending ? (sendTurn.variables?.id ?? null) : null;
  const retryingHere = retryTurn.isPending && retryTurn.variables?.threadId === activeId;
  const busyHere =
    retryingHere ||
    busyThread({
      activeId,
      creating: creatingThread,
      sending: sendTurn.isPending,
      pendingId: pendingThreadId,
    });

  // While a question is in flight the same list is re-read every 1.5 seconds, so the steps the
  // server records ("reading your sales") reach the screen as they happen. It stops the moment the
  // answer lands: the send settles, and `invalidateThread` fetches the finished list once. It reads
  // the mutation's own pending state, so there is no copy of it that could lag a render behind.
  const messagesQuery = useQuery({
    queryKey: messagesKey(activeId),
    enabled: !!activeId,
    queryFn: () => api(`/ai/sales-chat/threads/${activeId}/messages?limit=100`),
    refetchInterval: pollInterval(busyHere),
    refetchIntervalInBackground: false,
  });

  const [threadError, setThreadError] = React.useState(null);
  const updateThread = useMutation({
    mutationFn: ({ id, ...body }) =>
      api(`/ai/sales-chat/threads/${id}`, { method: "PATCH", body }),
    onSuccess: () => {
      setThreadError(null);
      queryClient.invalidateQueries({ queryKey: ["sales-chat", "threads"], exact: false });
    },
    onError: () => setThreadError(t("salesAssistant.threadActionFailed")),
  });

  const deleteThread = useMutation({
    mutationFn: ({ id }) => api(`/ai/sales-chat/threads/${id}`, { method: "DELETE" }),
    onSuccess: (_data, vars) => {
      setThreadError(null);
      queryClient.invalidateQueries({ queryKey: ["sales-chat", "threads"], exact: false });
      if (vars.id === activeId) setActiveId(null);
    },
    onError: () => setThreadError(t("salesAssistant.threadActionFailed")),
  });

  const threads = threadsQuery.data ?? [];
  const activeThread = threads.find((th) => th.id === activeId) ?? null;
  // Search filters the list server-side; the open thread's title must not
  // vanish from the header just because it fell out of the results.
  const knownTitlesRef = React.useRef(new Map());
  for (const th of threads) if (th.id && th.title) knownTitlesRef.current.set(th.id, th.title);
  const activeTitle = activeThread?.title ?? knownTitlesRef.current.get(activeId) ?? null;
  const [older, setOlder] = React.useState({ threadId: null, rows: [], done: false, busy: false });
  React.useEffect(() => { setOlder({ threadId: activeId, rows: [], done: false, busy: false }); }, [activeId]);
  const latestMessages = messagesQuery.data ?? [];
  const messages = React.useMemo(() => {
    const byId = new Map();
    for (const m of [...(older.threadId === activeId ? older.rows : []), ...latestMessages]) byId.set(m.id, m);
    return [...byId.values()];
  }, [older, activeId, latestMessages]);
  const canLoadOlder = !older.done && messages.length >= 100;
  const loadOlder = async () => {
    const seqs = messages.map((m) => m.sequence_no).filter((n) => n != null);
    if (!activeId || !seqs.length || older.busy) return;
    setOlder((o) => ({ ...o, busy: true }));
    try {
      const rows = await api(`/ai/sales-chat/threads/${activeId}/messages?limit=100&before_seq=${Math.min(...seqs)}`);
      setOlder((o) => ({
        threadId: activeId,
        rows: [...rows, ...o.rows],
        done: rows.length < 100,
        busy: false,
      }));
    } catch {
      setOlder((o) => ({ ...o, busy: false }));
      setThreadError(t("salesAssistant.messagesFailed"));
    }
  };
  // The finished call's lines the re-fetch has not confirmed yet, for this
  // thread only — a line drops out of this list the moment it appears in the
  // thread, so only genuinely unsaved lines keep the "not saved" mark.
  const endedUnsaved =
    !voice.calling &&
    endedTranscript &&
    (endedTranscript.threadId == null || endedTranscript.threadId === activeId)
      ? unsavedLiveLines(endedTranscript.lines, messages)
      : [];
  const examples = isAr ? EXAMPLES_AR : EXAMPLES_EN;

  // Follow the newest turn only when the owner is already near the
  // bottom (or just switched threads) — never yank them out of history
  // they scrolled up to read. Streaming growth follows the same rule.
  const nearBottomRef = React.useRef(true);
  React.useEffect(() => { nearBottomRef.current = true; }, [activeId]);
  React.useEffect(() => {
    const el = scrollRef.current;
    if (el && nearBottomRef.current) el.scrollTop = el.scrollHeight;
  }, [messages.length, busyHere, activeId, streamingText]);

  const send = (content, photoId = null) => {
    setSendError(null);
    setStoppedThreadId(null);
    setDrafts((d) => ({ ...d, [activeId ?? "new"]: "" }));
    setOutgoing({ threadId: activeId, content });
    // مفتاح ثابت للسؤال عبر المحاولات: إعادة الإرسال بعد timeout هي نفس السؤال مش سؤال جديد.
    const key = turnKeysRef.current.keyFor({ threadId: activeId, content });
    if (!activeId) {
      createThread.mutate({}, {
        onSuccess: (thread) => {
          turnKeysRef.current.move({ fromThreadId: null, toThreadId: thread.id, content });
          setActiveId(thread.id);
          setOutgoing({ threadId: thread.id, content });
          sendTurn.mutate({ id: thread.id, content, idempotency_key: key, photo_id: photoId, fromNew: true });
        },
        onError: (err) => {
          setOutgoing(null);
          setSendError(err ?? {});
          setDrafts((d) => ({ ...d, new: content }));
        },
      });
      return;
    }
    sendTurn.mutate({ id: activeId, content, idempotency_key: key, photo_id: photoId });
  };

  // «اسأل عن هذا الرقم» on an analytics card hands its question over as ?q=. The
  // question is PREFILLED and focused, never auto-sent: the owner may want to
  // change the period or the wording first, and a link must not spend a paid
  // analysis turn by itself (prefill is also what a shared/bookmarked link
  // should do). The param is cleared on consume (replace, so Back does not
  // resurrect it) — a refresh never re-asks. Works on mount and when q
  // arrives while the page is already open.
  const [searchParams, setSearchParams] = useSearchParams();
  const [composerFocusNonce, setComposerFocusNonce] = React.useState(0);
  React.useEffect(() => {
    const q = searchParams.get("q")?.trim();
    if (!q) return;
    setDrafts((d) => {
      const key = activeIdRef.current ?? "new";
      const existing = (d[key] ?? "").trim();
      // Never overwrite a draft the owner already typed.
      return existing && existing !== q ? d : { ...d, [key]: q };
    });
    setComposerFocusNonce((n) => n + 1);
    const next = new URLSearchParams(searchParams);
    next.delete("q");
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams]);

  const draft = drafts[activeId ?? "new"] ?? "";
  const chatSurface = (
    <div
      data-testid="assistant-chat"
      className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-background"
    >
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border px-3">
        <button
          type="button"
          onClick={() => setPanelOpen((v) => !v)}
          aria-label={t("salesAssistant.threads")}
          aria-haspopup="dialog"
          aria-expanded={panelOpen}
          aria-controls="assistant-threads-drawer"
          className="grid h-9 w-9 place-items-center rounded-lg text-muted-foreground hover:bg-surface lg:hidden"
        >
          {panelOpen ? <PanelLeftClose className="h-5 w-5" /> : <MessageSquareText className="h-5 w-5" />}
        </button>
        <button
          type="button"
          data-testid="assistant-sidebar-toggle"
          onClick={() => changeSidebar({ collapsed: !sidebar.collapsed })}
          aria-label={sidebar.collapsed ? t("salesAssistant.sidebarShow") : t("salesAssistant.sidebarHide")}
          aria-expanded={!sidebar.collapsed}
          title={sidebar.collapsed ? t("salesAssistant.sidebarShow") : t("salesAssistant.sidebarHide")}
          className="hidden h-9 w-9 place-items-center rounded-lg text-muted-foreground hover:bg-surface lg:grid"
        >
          {sidebar.collapsed ? (
            <PanelLeftOpen className="h-5 w-5" />
          ) : (
            <PanelLeftClose className="h-5 w-5" />
          )}
        </button>
        <h1 className="min-w-0 flex-1 truncate text-[15px] font-semibold">
          {activeTitle ? activeTitle : t("nav.salesAssistant")}
        </h1>
      </div>

      <div ref={scrollRef} data-testid="assistant-chat-scroll"
        onScroll={(e) => {
          const el = e.currentTarget;
          nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 160;
        }}
        className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div className="flex w-full flex-1 flex-col px-3 py-2">
        {!activeId ? (
          <div data-testid="assistant-empty" className="flex flex-1 flex-col items-center justify-center gap-3 py-6 text-center animate-fade-in">
            <span className="grid h-14 w-14 place-items-center rounded-2xl bg-primary/10 text-primary shadow-sm">
              <Logo size={38} />
            </span>
            <div className="space-y-4">
              <p className="font-display text-[19px] font-semibold">
                {t("salesAssistant.emptyTitle")}
              </p>
              <p className="mx-auto max-w-md text-[13px] leading-6 text-muted-foreground">
                {t("salesAssistant.emptyHint")}
              </p>
            </div>
            <div className="grid w-full divide-y divide-border border-y border-border sm:grid-cols-2 sm:divide-y-0">
              {examples.map((ex, i) => {
                const Icon = EXAMPLE_ICONS[i % EXAMPLE_ICONS.length];
                return (
                  <button
                    key={ex}
                    type="button"
                    onClick={() => send(ex)}
                    disabled={creatingThread}
                    className="group flex items-center gap-3 px-3 py-2.5 text-start text-[12.5px] font-medium hover:bg-surface transition-colors disabled:opacity-50 sm:odd:border-e sm:odd:border-border sm:[&:nth-child(n+3)]:border-t sm:[&:nth-child(n+3)]:border-border"
                  >
                    <span className="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-surface text-primary group-hover:bg-primary/10 transition-colors">
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className="min-w-0">{ex}</span>
                  </button>
                );
              })}
            </div>
            <p className="flex items-center gap-3 text-[11px] text-muted-foreground/80">
              <ShieldCheck className="h-3.5 w-3.5" />
              {t("salesAssistant.groundingNote")}
            </p>
          </div>
        ) : messagesQuery.isLoading ? (
          <p className="py-12 text-center text-[12.5px] text-muted-foreground">
            {t("salesAssistant.loading")}
          </p>
        ) : messagesQuery.isError && !messages.length ? (
          <div role="alert" className="py-12 text-center text-[13px]">
            <p className="text-destructive">{t("salesAssistant.messagesFailed")}</p>
            <button type="button" onClick={() => messagesQuery.refetch()}
              className="mt-2 font-semibold text-primary underline">
              {t("common.retry", "Retry")}
            </button>
          </div>
        ) : (
          <>
          {canLoadOlder ? (
            <p className="py-2 text-center">
              <button type="button" data-testid="assistant-load-older" onClick={loadOlder} disabled={older.busy}
                className="text-[12px] font-semibold text-primary underline disabled:opacity-50">
                {older.busy ? t("salesAssistant.loadingOlder") : t("salesAssistant.loadOlder")}
              </button>
            </p>
          ) : null}
          <MessageList
            messages={messages}
            outgoing={
              outgoing &&
              (outgoing.threadId ?? null) === (activeId ?? null) &&
              !questionAlreadyListed(messages, outgoing.content)
                ? outgoing.content
                : null
            }
            pending={busyHere && !sentQuestionIsAnswered(messages, outgoing?.content)}
            streaming={streamingText}
            onRetry={(m) => retryTurn.mutate({ threadId: activeId, messageId: m.id })}
            retrying={retryingHere}
            memoryNotices={memoryNotices}
            onChip={(value) => { if (!busyHere) send(value); }}
            // The live transcript renders IN the thread while the call runs:
            // final lines as voice bubbles, partial captions as interim. Only
            // for this thread — switching threads mid-call hides it here.
            liveTranscript={
              voice.calling && (voice.callThreadId == null || voice.callThreadId === activeId)
                ? { lines: voice.transcript, interim: voice.interim }
                : endedUnsaved.length > 0
                  ? { lines: endedUnsaved, interim: null, unsaved: true }
                  : null
            }
          />
          </>
        )}
        <PlanApprovalInbox />
        <DraftReviewQueue />
        </div>
      </div>

      <Composer
        value={draft}
        onChange={(v) => {
          if (sendError) setSendError(null);
          setDrafts((d) => ({ ...d, [activeId ?? "new"]: v }));
        }}
        error={sendError ? t(sendErrorMessageKey(sendError)) : null}
        onSend={send}
        disabled={busyHere}
        generating={
          retryingHere || (sendTurn.isPending && pendingThreadId === activeId)
        }
        onStop={stopTurn}
        stoppedNotice={
          stoppedThreadId && stoppedThreadId === activeId
            ? t("salesAssistant.stoppedWaiting")
            : null
        }
        // المكالمة بتحصل في نفس المحادثة المفتوحة
        threadId={activeId ?? undefined}
        focusNonce={composerFocusNonce}
      />
    </div>
  );

  const sidebarBody = (
    <>
      {threadsQuery.isError ? (
        <div role="alert" className="border-b border-border px-4 py-2.5 text-[12px] text-destructive">
          {t("salesAssistant.threadsFailed")}{" "}
          <button type="button" onClick={() => threadsQuery.refetch()}
            className="font-semibold text-primary underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      ) : null}
      {threadError ? (
        <p role="alert" className="border-b border-border px-4 py-2.5 text-[12px] text-destructive">
          {threadError}
        </p>
      ) : null}
      <ThreadListPanel
        threads={threads}
        activeId={activeId}
        onSelect={(th) => {
          setActiveId(th.id);
          setPanelOpen(false);
        }}
        onNew={() => {
          setActiveId(null);
          setPanelOpen(false);
        }}
        onRename={(th, title) => updateThread.mutate({ id: th.id, title })}
        onArchive={(th) => updateThread.mutate({ id: th.id, status: "archived" })}
        onRestore={(th) => updateThread.mutate({ id: th.id, status: "active" })}
        onDelete={(th) => deleteThread.mutate({ id: th.id })}
        search={search}
        onSearchChange={setSearch}
      />
      <label className="flex cursor-pointer items-center gap-3 border-t border-border px-4 py-2.5 text-[12px] text-muted-foreground select-none">
        <input
          type="checkbox"
          checked={includeArchived}
          onChange={(e) => setIncludeArchived(e.target.checked)}
          className="accent-[hsl(var(--primary))]"
        />
        {t("salesAssistant.showArchived")}
      </label>
      {/* The agent settings page is reachable from here, not by URL only. */}
      <Link
        to="/settings/agents"
        data-testid="assistant-agent-settings-link"
        className="flex items-center gap-3 border-t border-border px-4 py-2.5 text-[12px] font-medium text-primary hover:underline"
      >
        <Settings className="h-3.5 w-3.5" />
        {t("salesAssistant.agentSettings")}
      </Link>
    </>
  );

  return (
      <div
      data-testid="assistant-workspace"
      className={`flex h-full min-h-0 w-full overflow-hidden bg-background ${dragging ? "select-none" : ""}`}
    >
      {/* thread sidebar: fixed from lg up, a drawer over a backdrop below. It scrolls on its own. */}
      {!sidebar.collapsed && isDesktop && (
        <aside
          data-testid="assistant-sidebar"
          style={{ width: sidebar.width }}
          className="relative hidden h-full shrink-0 flex-col overflow-hidden border-e border-border bg-surface/60 lg:flex"
        >
          {sidebarBody}
        </aside>
      )}
      {!sidebar.collapsed && isDesktop && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t("salesAssistant.sidebarResize")}
          aria-valuemin={SIDEBAR_MIN}
          aria-valuemax={SIDEBAR_MAX}
          aria-valuenow={sidebar.width}
          tabIndex={0}
          data-testid="assistant-sidebar-handle"
          data-dragging={dragging ? "true" : "false"}
          onKeyDown={onHandleKey}
          onDoubleClick={() => changeSidebar({ width: 280 })}
          className="group relative z-10 hidden w-0 shrink-0 lg:block"
        >
          {/* Zero width, so it takes no room from the list or the chat: the grab strip (6 px wide) is
              laid over the list's edge. A thin line shows on hover or while dragging. */}
          <span
            data-testid="assistant-sidebar-grab"
            className="absolute inset-y-0 -start-[3px] w-1.5 cursor-col-resize touch-none select-none"
            onPointerDown={onHandleDown}
            onPointerMove={onHandleMove}
            onPointerUp={onHandleUp}
            onPointerCancel={onHandleUp}
          >
            <span
              className={`pointer-events-none absolute inset-y-0 start-1/2 w-0.5 -translate-x-1/2 rounded-full transition-colors ${
                dragging ? "bg-primary" : "bg-transparent group-hover:bg-primary/50 group-focus-visible:bg-primary"
              }`}
            />
          </span>
        </div>
      )}

        {panelOpen && !isDesktop && (
          <div ref={threadsDrawerRef} id="assistant-threads-drawer"
            className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true"
            aria-label={t("salesAssistant.threads")}>
            <div
              className="absolute inset-0 bg-black/45 backdrop-blur-[2px]"
              onClick={() => setPanelOpen(false)}
              aria-hidden
            />
            <div className="relative ms-auto flex h-full w-[86%] max-w-[340px] flex-col bg-card shadow-2xl animate-fade-in">
              <div className="flex items-center justify-between border-b border-border px-3 py-2.5">
                <span className="text-[13px] font-semibold">{t("salesAssistant.threads")}</span>
                <button
                  type="button"
                  onClick={() => setPanelOpen(false)}
                  aria-label={t("common.close", "Close")}
                  className="rounded-lg p-1.5 text-muted-foreground hover:bg-surface"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {sidebarBody}
            </div>
          </div>
        )}

        {chatSurface}
    </div>
  );
}
