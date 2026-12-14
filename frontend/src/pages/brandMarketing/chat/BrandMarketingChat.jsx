import React from "react";
import { History, MessageSquarePlus, X } from "lucide-react";
import Composer from "./Composer";
import MessageList from "./MessageList";
import RecentsList from "./RecentsList";
import chatApi from "./chatApi";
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
  const [context, setContext] = React.useState(contextProp || null);

  const draftsRef = React.useRef({});
  const sendingRef = React.useRef(false);
  const requestSeqRef = React.useRef(0);
  const notifiedIdRef = React.useRef(initialThreadId);
  const activeIdRef = React.useRef(initialThreadId);
  activeIdRef.current = activeId;

  // A new selection handed in by the shell (e.g. «اتكلم عن البوست ده»)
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
      setThreads(payload);
      return payload;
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
        else setError(errorAr(e, "مش قادرين نحمّل المحادثة دي، جرّب تاني."));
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
        else setError(errorAr(e, "مش قادرين نحمّل محادثاتك، جرّب تاني."));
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
        else setError(errorAr(e, "البحث ما كملش، جرّب تاني."));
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
        setArchivedThreads(await client.listThreads({ archived: true }));
      } catch (e) {
        setError(errorAr(e, "مش قادرين نحمّل المؤرشفة، جرّب تاني."));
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
      setError(errorAr(e, "الأرشفة ما كملتش، جرّب تاني."));
    }
  };

  const restoreThread = async (thread) => {
    try {
      await client.archiveThread(thread.id, false);
      setArchivedThreads((rows) => rows.filter((t) => t.id !== thread.id));
      setThreads((rows) => [{ ...thread, status: "active" }, ...rows]);
    } catch (e) {
      setError(errorAr(e, "الاسترجاع ما كملش، جرّب تاني."));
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
      setError(errorAr(e, "تغيير الاسم ما كملش، جرّب تاني."));
    }
  };

  const loadOlder = async () => {
    if (!activeId || loadingOlder || messages.length === 0) return;
    setLoadingOlder(true);
    try {
      const { messages: rows, hasMore: more } = await client.listMessages(activeId, {
        beforeSeq: messages[0].sequence_no ?? undefined,
      });
      setMessages((current) => {
        const known = new Set(current.map((m) => m.id));
        return [...rows.filter((m) => !known.has(m.id)), ...current];
      });
      setHasMore(more);
    } catch (e) {
      setError(errorAr(e, "مش قادرين نحمّل رسايل أقدم، جرّب تاني."));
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
      let threadId = activeIdRef.current;
      if (!threadId) {
        // The thread is born on the server at first send — «محادثة
        // جديدة» alone never creates an empty thread in recents.
        const created = await client.createThread({});
        threadId = created.id;
        setActiveId(threadId);
        activeIdRef.current = threadId;
        notifyThread(threadId);
        bumpThread(created, text);
        draftsRef.current[threadId] = "";
      }
      const result = await client.sendMessage(threadId, {
        message: text,
        context,
        idempotencyKey,
      });
      setMessages((current) =>
        mergeMessages(current, [result.userMessage, result.assistantMessage]),
      );
      if (result.thread) bumpThread(result.thread, text);
      else
        setThreads((rows) =>
          rows.map((t) =>
            t.id === threadId ? { ...t, updated_at: new Date().toISOString() } : t,
          ),
        );
      onActivity?.();
    } catch (e) {
      if (isThreadsUnavailable(e)) setUnavailable(true);
      setMessages((current) =>
        current.map((m) =>
          m.idempotency_key === idempotencyKey ? { ...m, status: "failed" } : m,
        ),
      );
      setError(errorAr(e, "الرسالة ما اتبعتتش، جرّب تاني."));
    } finally {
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
    if (!message?.idempotency_key) return;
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
    setCardBusy(true);
    setError("");
    try {
      await client.decidePost(card.spec_id, decision, reason);
      const titles = {
        approved: "اتعتمد البوست",
        rejected: "اترفض البوست واتوقف",
        changes_requested: "اتسجل طلب التعديل",
      };
      appendSystemCard({
        kind: "result",
        title: titles[decision] || "اتسجل قرارك",
        note:
          decision === "approved" && mode === "shadow"
            ? "الاعتماد اتسجل، والجدولة الفعلية لسه مش مفعّلة في الوضع التجريبي."
            : null,
      });
      onActivity?.();
    } catch (e) {
      setError(errorAr(e, "القرار ما اتسجلش، جرّب تاني."));
    } finally {
      setCardBusy(false);
    }
  };

  const confirm = async (card) => {
    if (cardBusy || !card.confirmation_token) return;
    setCardBusy(true);
    setError("");
    try {
      const result = await client.confirmAction(card.confirmation_token);
      if (result) setMessages((current) => mergeMessages(current, [result]));
      onActivity?.();
    } catch (e) {
      setError(errorAr(e, "التأكيد ما كملش — ممكن يكون انتهى وقته، اطلب الإجراء من جديد."));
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
      else setError(errorAr(e, "مش قادرين نحمّل محادثاتك، جرّب تاني."));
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
      dir="rtl"
      className="flex h-full min-h-0 w-full bg-background text-foreground"
      aria-label="شات تسويق البراند"
      data-testid="bm-chat"
    >
      {showRecents ? (
        <aside className="hidden w-72 shrink-0 border-e border-border bg-background lg:block">
          {recents}
        </aside>
      ) : null}

      {showRecents && drawerOpen ? (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-label="المحادثات الأخيرة">
          <button
            type="button"
            aria-label="اقفل قائمة المحادثات"
            className="absolute inset-0 bg-black/40"
            onClick={() => setDrawerOpen(false)}
          />
          <aside className="absolute inset-y-0 start-0 flex w-80 max-w-[85vw] flex-col bg-background shadow-xl">
            <div className="flex shrink-0 items-center justify-between px-3 pt-3">
              <h2 className="text-sm font-semibold">الأخيرة</h2>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="اقفل"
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
              aria-label="المحادثات الأخيرة"
              data-testid="bm-recents-open"
              className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2 lg:hidden"
            >
              <History className="h-5 w-5" aria-hidden="true" />
            </button>
          ) : null}
          <h2 dir="auto" className="min-w-0 flex-1 truncate text-[15px] font-semibold">
            {activeThread ? threadTitle(activeThread) : "محادثة جديدة"}
          </h2>
          <button
            type="button"
            onClick={startNewChat}
            aria-label="محادثة جديدة"
            data-testid="bm-new-chat-header"
            className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-2"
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
            <h3 className="text-base font-semibold">المحادثات المحفوظة لسه مش متاحة</h3>
            <p className="max-w-md text-sm leading-6 text-muted-foreground">
              شات التسويق بيتبني دلوقتي — أول ما يفتح هتلاقي محادثاتك محفوظة
              هنا وتقدر ترجعلها في أي وقت. مفيش حاجة اتبعتت أو اتنشرت.
            </p>
            <button
              type="button"
              onClick={retryLoad}
              className="min-h-11 rounded-xl border border-border bg-card px-4 py-2 text-sm font-medium transition-colors hover:bg-surface focus-visible:outline-2"
            >
              جرّب تاني
            </button>
          </div>
        ) : (
          <MessageList
            messages={messages}
            loading={loadingThread}
            sending={sending}
            hasMore={hasMore}
            loadingOlder={loadingOlder}
            onLoadOlder={loadOlder}
            onRetry={retry}
            cardBusy={cardBusy}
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
          sending={sending}
          disabled={composerDisabled}
          disabledReason={
            unavailable
              ? "الشات لسه مش متاح في البيئة دي."
              : !listReady
                ? "بنحمّل محادثاتك…"
                : null
          }
          context={context}
          onClearContext={clearContext}
          mode={mode}
          focusSignal={focusSignal}
        />
      </div>
    </section>
  );
}
