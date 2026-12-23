import React from "react";
import { bm, useBmLang } from "../i18n";
import { History, MessageSquarePlus, X } from "lucide-react";
import Composer from "./Composer";
import MessageList from "./MessageList";
import RecentsList from "./RecentsList";
import chatApi from "./chatApi";
import useDrawerFocus from "@/lib/useDrawerFocus";
import {
  errorAr,
  isThreadsUnavailable,
  mergeMessages,
  newIdempotencyKey,
  threadTitle,
} from "./chatModel";

/**
 * Brand Marketing clean chat (slice C): a normal full chat like the
 * FIHRIST agent, marketing-scoped. Full-height, pinned composer, real
 * persisted threads/recents/search/archive, human context chip in the
 * composer, structured decision cards inline, honest shadow/brain-off
 * states. No intent chips, no templates, no regex routing, no attach/mic.
 *
 * The shell slice mounts this inside its full-height workspace layout and
 * owns routing/gates; see CONTRACT.md for props and the backend contract.
 * `enabled=false` renders nothing and fires no API call, so gate-blocked
 * states can never leak a marketing request through the chat.
 */
export default function BrandMarketingChat({
  mode,
  enabled = true,
  initialThreadId = null,
  onThreadChange,
  context: contextProp,
  onClearContext,
  onContextChange,
  onNavigate,
  onActivity,
  showRecents = true,
  client = chatApi,
}) {
  const lang = useBmLang();
  const [threads, setThreads] = React.useState([]);
  const [archivedThreads, setArchivedThreads] = React.useState([]);
  const [showArchived, setShowArchived] = React.useState(false);
  const [activeId, setActiveId] = React.useState(initialThreadId);
  const [messages, setMessages] = React.useState([]);
  const [hasMore, setHasMore] = React.useState(false);
  const [loadingList, setLoadingList] = React.useState(true);
  const [listReady, setListReady] = React.useState(false);
  const [unavailable, setUnavailable] = React.useState(false);
  const [loadingThread, setLoadingThread] = React.useState(false);
  const [loadingOlder, setLoadingOlder] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const [searching, setSearching] = React.useState(false);
  const [draft, setDraft] = React.useState("");
  const [sending, setSending] = React.useState(false);
  const [cardBusy, setCardBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const [focusSignal, setFocusSignal] = React.useState(0);
  const [brainConfigured, setBrainConfigured] = React.useState(null);
  const [decidedCards, setDecidedCards] = React.useState(() => new Set());
  const [confirmedCards, setConfirmedCards] = React.useState(() => new Set());
  const [context, setContext] = React.useState(contextProp || null);

  const draftsRef = React.useRef({});
  const sendingRef = React.useRef(false);
  // Stop-generation: aborting stops the wait/stream. The server may
  // still finish and store the turn, so the bubble says the answer may
  // still land — never a fake server-side cancellation.
  const turnAbortRef = React.useRef(null);
  const stopTurn = () => turnAbortRef.current?.abort();
  const recentsDrawerRef = useDrawerFocus({
    open: drawerOpen,
    onClose: () => setDrawerOpen(false),
  });
  const requestSeqRef = React.useRef(0);
  const notifiedIdRef = React.useRef(initialThreadId);
  const activeIdRef = React.useRef(initialThreadId);
  activeIdRef.current = activeId;
  // Stable client_key per create attempt: a retried first send (lost
  // response) replays the same thread instead of piling up duplicates.
  const pendingCreateRef = React.useRef(null);

  // A new selection handed in by the shell (e.g. «الحديث عن هذا المنشور»)
  // replaces the chip; clearing/selecting inside the chat updates local
  // state and notifies the shell, which may then re-render with its own.
  const contextPropKey = contextProp ? `${contextProp.kind}:${contextProp.id}` : "";
  const lastContextPropKeyRef = React.useRef(contextPropKey);
  React.useEffect(() => {
    if (lastContextPropKeyRef.current !== contextPropKey) {
      lastContextPropKeyRef.current = contextPropKey;
      setContext(contextProp || null);
    }
  }, [contextProp, contextPropKey]);

  const notifyThread = React.useCallback(
    (id) => {
      if (notifiedIdRef.current !== id) {
        notifiedIdRef.current = id;
        onThreadChange?.(id);
      }
    },
    [onThreadChange],
  );

  const loadThreads = React.useCallback(
    async (q = "") => {
      const payload = await client.listThreads({ q });
      const rows = Array.isArray(payload) ? payload : payload?.threads || [];
      if (!Array.isArray(payload) && payload?.brainConfigured != null)
        setBrainConfigured(payload.brainConfigured);
      setThreads(rows);
      return rows;
    },
    [client],
  );

  const openThread = React.useCallback(
    async (threadId) => {
      const seq = ++requestSeqRef.current;
      setActiveId(threadId);
      notifyThread(threadId);
      setDraft(draftsRef.current[threadId || "new"] || "");
      setError("");
      if (!threadId) {
        setMessages([]);
        setHasMore(false);
        setLoadingThread(false);
        return;
      }
      setLoadingThread(true);
      try {
        const { messages: rows, hasMore: more } = await client.listMessages(threadId);
        if (requestSeqRef.current !== seq) return;
        setMessages(rows);
        setHasMore(more);
      } catch (e) {
        if (requestSeqRef.current !== seq) return;
        if (isThreadsUnavailable(e)) setUnavailable(true);
        else setError(errorAr(e, bm(lang, "تعذّر تحميل هذه المحادثة، حاول مرة أخرى.", "Could not load this conversation, try again."), lang));
        setMessages([]);
      } finally {
        if (requestSeqRef.current === seq) setLoadingThread(false);
      }
    },
    [client, notifyThread],
  );

  // First load: recents, then the routed thread if any. No auto-open of
  // the latest thread — chat home starts clean, recents are one tap away
  // (same as the FIHRIST agent).
  React.useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    (async () => {
      setLoadingList(true);
      try {
        await loadThreads();
        if (cancelled) return;
        setListReady(true);
        setUnavailable(false);
        if (initialThreadId) await openThread(initialThreadId);
      } catch (e) {
        if (cancelled) return;
        if (isThreadsUnavailable(e)) setUnavailable(true);
        else setError(errorAr(e, bm(lang, "تعذّر تحميل محادثاتك، حاول مرة أخرى.", "Could not load your conversations, try again."), lang));
      } finally {
        if (!cancelled) setLoadingList(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // Mount-only: initialThreadId changes are handled below.
  }, [enabled]);

  // Route-driven thread switch (deep link / shell sidebar recents).
  React.useEffect(() => {
    if (!enabled || !listReady) return;
    if (initialThreadId !== activeIdRef.current) openThread(initialThreadId);
  }, [enabled, listReady, initialThreadId, openThread]);

  // Search is server-side over titles + message text, debounced.
  const firstSearchRef = React.useRef(true);
  React.useEffect(() => {
    if (!enabled || !listReady) return;
    if (firstSearchRef.current) {
      firstSearchRef.current = false;
      return;
    }
    setSearching(true);
    const timer = setTimeout(async () => {
      try {
        await loadThreads(search);
        setError("");
      } catch (e) {
        if (isThreadsUnavailable(e)) setUnavailable(true);
        else setError(errorAr(e, bm(lang, "لم يكتمل البحث، حاول مرة أخرى.", "The search did not complete, try again."), lang));
      } finally {
        setSearching(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [enabled, listReady, search, loadThreads]);

  const toggleArchived = async () => {
    const next = !showArchived;
    setShowArchived(next);
    if (next) {
      try {
        const payload = await client.listThreads({ archived: true });
        setArchivedThreads(Array.isArray(payload) ? payload : payload?.threads || []);
      } catch (e) {
        setError(errorAr(e, bm(lang, "تعذّر تحميل المحادثات المؤرشفة، حاول مرة أخرى.", "Could not load archived conversations, try again."), lang));
      }
    }
  };

  const startNewChat = () => {
    setDrawerOpen(false);
    openThread(null);
    setFocusSignal((n) => n + 1);
  };

  const selectThread = (thread) => {
    setDrawerOpen(false);
    if (thread.id !== activeId) openThread(thread.id);
  };

  const archiveThread = async (thread) => {
    try {
      await client.archiveThread(thread.id, true);
      setThreads((rows) => rows.filter((t) => t.id !== thread.id));
      setArchivedThreads((rows) => [{ ...thread, status: "archived" }, ...rows]);
      if (thread.id === activeId) openThread(null);
    } catch (e) {
      setError(errorAr(e, bm(lang, "لم تكتمل الأرشفة، حاول مرة أخرى.", "Archiving did not complete, try again."), lang));
    }
  };

  const restoreThread = async (thread) => {
    try {
      await client.archiveThread(thread.id, false);
      setArchivedThreads((rows) => rows.filter((t) => t.id !== thread.id));
      setThreads((rows) => [{ ...thread, status: "active" }, ...rows]);
    } catch (e) {
      setError(errorAr(e, bm(lang, "لم يكتمل الاسترجاع، حاول مرة أخرى.", "Restoring did not complete, try again."), lang));
    }
  };

  const renameThread = async (thread, title) => {
    try {
      const updated = await client.renameThread(thread.id, title);
      const apply = (rows) =>
        rows.map((t) => (t.id === thread.id ? { ...t, title: updated?.title ?? title } : t));
      setThreads(apply);
      setArchivedThreads(apply);
    } catch (e) {
      setError(errorAr(e, bm(lang, "لم يكتمل تغيير الاسم، حاول مرة أخرى.", "Renaming did not complete, try again."), lang));
    }
  };

  const loadOlder = async () => {
    if (!activeId || loadingOlder || messages.length === 0) return;
    const threadId = activeId;
    setLoadingOlder(true);
    try {
      const { messages: rows, hasMore: more } = await client.listMessages(threadId, {
        beforeSeq: messages[0].sequence_no ?? undefined,
      });
      if (activeIdRef.current !== threadId) return;
      setMessages((current) => {
        const known = new Set(current.map((m) => m.id));
        return [...rows.filter((m) => !known.has(m.id)), ...current];
      });
      setHasMore(more);
    } catch (e) {
      setError(errorAr(e, bm(lang, "تعذّر تحميل رسائل أقدم، حاول مرة أخرى.", "Could not load older messages, try again."), lang));
    } finally {
      setLoadingOlder(false);
    }
  };

  const bumpThread = (thread, fallbackTitle) => {
    if (!thread?.id) return;
    setThreads((rows) => {
      const rest = rows.filter((t) => t.id !== thread.id);
      return [{ ...thread, title: thread.title || fallbackTitle || null }, ...rest];
    });
  };

  const doSend = async ({ text, idempotencyKey }) => {
    if (sendingRef.current) return;
    sendingRef.current = true;
    setSending(true);
    setError("");
    const controller = new AbortController();
    turnAbortRef.current = controller;
    // Captured at send time: a thread switch mid-flight must never
    // merge this turn (or its failure) into the newly opened thread.
    const capturedThreadId = activeIdRef.current;
    const optimistic = {
      id: `local-${idempotencyKey}`,
      role: "merchant",
      body: text,
      cards: [],
      created_at: new Date().toISOString(),
      provenance: null,
      status: "pending",
      idempotency_key: idempotencyKey,
    };
    setMessages((current) =>
      current.some((m) => m.idempotency_key === idempotencyKey)
        ? current.map((m) =>
            m.idempotency_key === idempotencyKey ? { ...m, status: "pending" } : m,
          )
        : [...current, optimistic],
    );
    try {
      let threadId = capturedThreadId;
      if (!threadId) {
        // The thread is born on the server at first send — «محادثة
        // جديدة» alone never creates an empty thread in recents.
        // clientKey is stable for this attempt (same idempotency key
        // on retry ⇒ same client_key ⇒ same server thread).
        if (pendingCreateRef.current?.idempotencyKey !== idempotencyKey) {
          pendingCreateRef.current = {
            idempotencyKey,
            clientKey: newIdempotencyKey(),
          };
        }
        const created = await client.createThread({
          clientKey: pendingCreateRef.current.clientKey,
          signal: controller.signal,
        });
        threadId = created.id;
        pendingCreateRef.current = null;
        bumpThread(created, text);
        draftsRef.current[threadId] = "";
        if (activeIdRef.current === capturedThreadId) {
          setActiveId(threadId);
          activeIdRef.current = threadId;
          notifyThread(threadId);
        }
      }
      const result = await client.sendMessage(threadId, {
        message: text,
        context,
        idempotencyKey,
        signal: controller.signal,
      });
      if (activeIdRef.current === threadId) {
        setMessages((current) =>
          mergeMessages(current, [result.userMessage, result.assistantMessage]),
        );
      }
      if (result.thread) bumpThread(result.thread, text);
      else
        setThreads((rows) =>
          rows.map((t) =>
            t.id === threadId ? { ...t, updated_at: new Date().toISOString() } : t,
          ),
        );
      onActivity?.();
    } catch (e) {
      if (e?.name === "AbortError") {
        // Owner pressed Stop: not a failure, no error banner. The
        // bubble keeps the question with a "stopped waiting" note; its
        // idempotency key stays, so a retry replays the same turn
        // instead of double-posting if the server did store it.
        if (activeIdRef.current === capturedThreadId || capturedThreadId === null) {
          setMessages((current) =>
            current.map((m) =>
              m.idempotency_key === idempotencyKey ? { ...m, status: "stopped" } : m,
            ),
          );
        }
      } else if (activeIdRef.current === capturedThreadId || capturedThreadId === null) {
        if (isThreadsUnavailable(e)) setUnavailable(true);
        setMessages((current) =>
          current.map((m) =>
            m.idempotency_key === idempotencyKey ? { ...m, status: "failed" } : m,
          ),
        );
        setError(errorAr(e, bm(lang, "لم تُرسل الرسالة، حاول مرة أخرى.", "The message was not sent, try again."), lang));
      }
    } finally {
      if (turnAbortRef.current === controller) turnAbortRef.current = null;
      sendingRef.current = false;
      setSending(false);
    }
  };

  const send = () => {
    const text = draft.trim();
    if (!text || sendingRef.current) return;
    setDraft("");
    draftsRef.current[activeId || "new"] = "";
    doSend({ text, idempotencyKey: newIdempotencyKey() });
  };

  const retry = (message) => {
    if (!message) return;
    if (message.role === "assistant") {
      // Server-stored failed turn: replaying its key would only return
      // the stored failure. Re-run the merchant's words as a new turn
      // with a fresh key.
      const index = messages.findIndex((m) => m.id === message.id);
      const merchant = [...messages.slice(0, index < 0 ? messages.length : index)]
        .reverse()
        .find((m) => m.role === "merchant");
      if (!merchant?.body) return;
      doSend({ text: merchant.body, idempotencyKey: newIdempotencyKey() });
      return;
    }
    if (!message.idempotency_key) return;
    // Local send failure: same key, so a turn the server did store
    // replays instead of double-posting.
    doSend({ text: message.body, idempotencyKey: message.idempotency_key });
  };

  const appendSystemCard = (card) => {
    setMessages((current) => [
      ...current,
      {
        id: `system-${card.kind}-${Date.now()}`,
        role: "assistant",
        body: "",
        cards: [card],
        created_at: new Date().toISOString(),
        provenance: null,
        status: "sent",
        idempotency_key: null,
      },
    ]);
  };

  const decide = async (card, decision, reason = null) => {
    if (cardBusy) return;
    const threadId = activeIdRef.current;
    setCardBusy(true);
    setError("");
    try {
      await client.decidePost(card.spec_id, decision, reason, {
        revision: card.revision,
        spec_hash: card.spec_hash,
      });
      setDecidedCards((current) =>
        new Set(current).add(`${card.spec_id}:${card.revision}:${card.spec_hash}`),
      );
      const titles = {
        approved: bm(lang, "اعتُمد المنشور", "Post approved"),
        rejected: bm(lang, "رُفض المنشور وأُوقف", "Post rejected and stopped"),
        changes_requested: bm(lang, "سُجّل طلب التعديل", "Change request recorded"),
      };
      if (activeIdRef.current === threadId) {
        appendSystemCard({
          kind: "result",
          title: titles[decision] || bm(lang, "سُجّل قرارك", "Your decision was recorded"),
          note:
            decision === "approved" && mode === "shadow"
              ? bm(lang, "سُجّل الاعتماد، والجدولة الفعلية لم تُفعَّل بعد في الوضع التجريبي.", "Approval recorded; real scheduling is not activated yet in trial mode.")
              : null,
        });
      }
      onActivity?.();
    } catch (e) {
      if (activeIdRef.current === threadId)
        setError(errorAr(e, bm(lang, "لم يُسجَّل القرار، حاول مرة أخرى.", "The decision was not recorded, try again."), lang));
    } finally {
      setCardBusy(false);
    }
  };

  const confirm = async (card) => {
    if (cardBusy || !card.confirmation_token) return;
    const threadId = activeIdRef.current;
    setCardBusy(true);
    setError("");
    try {
      const result = await client.confirmAction(card.confirmation_token);
      setConfirmedCards((current) => new Set(current).add(card.confirmation_token));
      if (result && activeIdRef.current === threadId)
        setMessages((current) => mergeMessages(current, [result]));
      onActivity?.();
    } catch (e) {
      if (activeIdRef.current === threadId)
        setError(errorAr(e, bm(lang, "لم يكتمل التأكيد — ربما انتهت مدته، اطلب الإجراء من جديد.", "Confirmation did not complete — it may have expired; request the action again."), lang));
    } finally {
      setCardBusy(false);
    }
  };

  const selectCandidate = (candidate) => {
    const next = {
      kind: candidate.kind,
      id: candidate.id,
      revision: candidate.revision ?? null,
      spec_hash: candidate.spec_hash ?? null,
      label: candidate.headline || candidate.title || null,
    };
    setContext(next);
    onContextChange?.(next);
    setFocusSignal((n) => n + 1);
  };

  const clearContext = () => {
    setContext(null);
    onClearContext?.();
    onContextChange?.(null);
  };

  const changeDraft = (value) => {
    setDraft(value);
    draftsRef.current[activeId || "new"] = value;
  };

  const retryLoad = async () => {
    setError("");
    setLoadingList(true);
    try {
      await loadThreads(search);
      setListReady(true);
      setUnavailable(false);
    } catch (e) {
      if (isThreadsUnavailable(e)) setUnavailable(true);
      else setError(errorAr(e, bm(lang, "تعذّر تحميل محادثاتك، حاول مرة أخرى.", "Could not load your conversations, try again."), lang));
    } finally {
      setLoadingList(false);
    }
  };

  if (!enabled) return null;

  const activeThread = threads.find((t) => t.id === activeId) || null;
  const composerDisabled = unavailable || !listReady;
  const recents = (
    <RecentsList
      threads={threads}
      archivedThreads={archivedThreads}
      activeId={activeId}
      search={search}
      onSearchChange={setSearch}
      searching={searching}
      onNew={startNewChat}
      onSelect={selectThread}
      onArchive={archiveThread}
      onRestore={restoreThread}
      onRename={renameThread}
      showArchived={showArchived}
      onToggleArchived={toggleArchived}
      loading={loadingList && !listReady}
    />
  );

  return (
    <section
      dir={lang === "en" ? "ltr" : "rtl"}
      className="flex h-full min-h-0 w-full bg-background text-foreground"
      aria-label={bm(lang, "محادثة تسويق البراند", "Brand marketing chat")}
      data-testid="bm-chat"
    >
      {showRecents ? (
        <aside className="hidden w-72 shrink-0 border-e border-border bg-background lg:block">
          {recents}
        </aside>
      ) : null}

      {showRecents && drawerOpen ? (
        <div ref={recentsDrawerRef} id="bm-recents-drawer" className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label={bm(lang, "المحادثات الأخيرة", "Recent conversations")}>
          <button
            type="button"
            tabIndex={-1}
            aria-hidden="true"
            className="absolute inset-0 bg-black/40"
            onClick={() => setDrawerOpen(false)}
          />
          <aside className="absolute inset-y-0 start-0 flex w-80 max-w-[85vw] flex-col bg-background shadow-xl">
            <div className="flex shrink-0 items-center justify-between px-3 pt-3">
              <h2 className="text-sm font-semibold">{bm(lang, "الأخيرة", "Recent")}</h2>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label={bm(lang, "إغلاق", "Close")}
                className="grid h-10 w-10 place-items-center rounded-xl text-muted-foreground hover:bg-surface hover:text-foreground focus-visible:outline-2"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <div className="min-h-0 flex-1">{recents}</div>
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 shrink-0 items-center gap-2 border-b border-border px-3 sm:px-4">
          {showRecents ? (
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              aria-label={bm(lang, "المحادثات الأخيرة", "Recent conversations")}
              aria-haspopup="dialog"
              aria-expanded={drawerOpen}
              aria-controls="bm-recents-drawer"
              data-testid="bm-recents-open"
              className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 lg:hidden"
            >
              <History className="h-5 w-5" aria-hidden="true" />
            </button>
          ) : null}
          <h2 dir="auto" className="min-w-0 flex-1 truncate text-[15px] font-semibold">
            {activeThread ? threadTitle(activeThread, lang) : bm(lang, "محادثة جديدة", "New conversation")}
          </h2>
          <button
            type="button"
            onClick={startNewChat}
            disabled={!listReady || unavailable}
            aria-label={bm(lang, "محادثة جديدة", "New conversation")}
            data-testid="bm-new-chat-header"
            className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 disabled:opacity-50"
          >
            <MessageSquarePlus className="h-5 w-5" aria-hidden="true" />
          </button>
        </header>

        {error ? (
          <p
            role="alert"
            className="shrink-0 border-b border-border bg-destructive/5 px-4 py-2 text-center text-sm text-destructive"
          >
            {error}
          </p>
        ) : null}

        {unavailable ? (
          <div
            className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-6 text-center"
            data-testid="bm-chat-unavailable"
          >
            <h3 className="text-base font-semibold">{bm(lang, "المحادثات المحفوظة غير متاحة بعد", "Saved conversations are not available yet")}</h3>
            <p className="max-w-md text-sm leading-6 text-muted-foreground">
{bm(lang, "محادثة التسويق قيد الإنشاء الآن — بمجرد فتحها ستجد محادثاتك محفوظة هنا ويمكنك العودة إليها في أي وقت. لم يُرسل أو يُنشر شيء.", "The marketing chat is being built now — once it opens, you will find your conversations saved here and can return to them any time. Nothing was sent or published.")}
</p>
            <button
              type="button"
              onClick={retryLoad}
              className="min-h-11 rounded-xl border border-border bg-card px-4 py-2 text-sm font-medium transition-colors hover:bg-surface focus-visible:outline-2"
            >
{bm(lang, "حاول مرة أخرى", "Try again")}
</button>
          </div>
        ) : (
          <MessageList
            messages={messages}
            // Before the thread list lands, an empty message column
            // is "not loaded yet", not a proven empty chat.
            loading={loadingThread || !listReady}
            sending={sending}
            hasMore={hasMore}
            loadingOlder={loadingOlder}
            onLoadOlder={loadOlder}
            onRetry={retry}
            cardBusy={cardBusy}
            brainConfigured={brainConfigured}
            decidedCards={decidedCards}
            confirmedCards={confirmedCards}
            onDecide={decide}
            onConfirm={confirm}
            onSelectCandidate={selectCandidate}
            onNavigate={onNavigate}
          />
        )}

        <Composer
          value={draft}
          onChange={changeDraft}
          onSend={send}
          onStop={stopTurn}
          sending={sending}
          disabled={composerDisabled}
          disabledReason={
            unavailable
              ? bm(lang, "المحادثة غير متاحة بعد في هذه البيئة.", "The chat is not available in this environment yet.")
              : !listReady
                ? bm(lang, "جارٍ تحميل محادثاتك…", "Loading your conversations…")
                : null
          }
          context={context}
          onClearContext={clearContext}
          mode={mode}
          // Brain-off is warned once: the empty state carries it
          // before any message exists, the composer line after.
          brainConfigured={messages.length > 0 ? brainConfigured : null}
          focusSignal={focusSignal}
        />
      </div>
    </section>
  );
}
