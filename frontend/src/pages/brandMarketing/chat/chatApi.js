/**
 * Adapter between the clean chat UI and the Brand Marketing chat-threads
 * backend (slice A, merged in the integration branch).
 *
 * Wire contract (backend/app/modules/marketing/routers/workspace.py):
 * - GET    /marketing/workspace/chat/threads?search=&status=&limit=
 *          -> { threads, mode, brain_configured }
 * - POST   /marketing/workspace/chat/threads { title?, client_key? } -> thread
 * - GET    /marketing/workspace/chat/threads/{id} -> thread
 * - PATCH  /marketing/workspace/chat/threads/{id} { title?, status? } -> thread
 *          (archive = status:"archived", restore = status:"active", rename = title)
 * - GET    .../threads/{id}/messages?before_seq=&limit= -> { thread, messages }
 * - POST   .../threads/{id}/messages { message, context, idempotency_key }
 *          -> { thread, merchant_message, assistant_message, ... }
 *
 * No fallback to the one-shot endpoint and no fake/local recents: if the
 * surface is absent (flag off) the UI shows its honest unavailable state.
 * Decision/confirmation execution reuses the existing gated endpoints —
 * cards are the only gate; free-text approval approves nothing.
 */
import { api } from "@/lib/api";
import {
  contextSelection,
  normalizeMessage,
  normalizeMessages,
  normalizeThread,
  normalizeThreads,
} from "./chatModel";

const BASE = "/marketing/workspace/chat";

function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "")
      search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const chatApi = {
  /** Recents: newest first. `q` searches titles/message text server-side
   * (`search` on the wire). `archived: true` uses the server-side
   * status=archived filter — archived rows can never be crowded out of
   * a newest-first page by active threads. Returns the honest brain
   * state alongside the rows; dropping it hid brain-off from the UI. */
  async listThreads({ q = "", archived = false, limit = 50, signal } = {}) {
    const payload = await api(
      `${BASE}/threads${query({
        search: q.trim() || undefined,
        status: archived ? "archived" : undefined,
        limit,
      })}`,
      { signal },
    );
    return {
      threads: normalizeThreads(payload),
      brainConfigured: payload?.brain_configured ?? null,
      mode: payload?.mode ?? null,
    };
  },

  async createThread({ title, clientKey, signal } = {}) {
    const body = {};
    if (title) body.title = title;
    if (clientKey) body.client_key = clientKey;
    const payload = await api(`${BASE}/threads`, { method: "POST", body, signal });
    return normalizeThread(payload?.thread ?? payload);
  },

  async getThread(threadId, { signal } = {}) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}`, { signal });
    return normalizeThread(payload?.thread ?? payload);
  },

  /** Latest page first; `beforeSeq` is the oldest loaded message's
   * sequence_no and asks for the page before it. The backend sends no
   * has_more, so a full page is the honest signal there may be more.
   * Returns { messages, hasMore } oldest→newest. */
  async listMessages(threadId, { beforeSeq, limit = 50, signal } = {}) {
    const payload = await api(
      `${BASE}/threads/${encodeURIComponent(threadId)}/messages${query({
        before_seq: beforeSeq ?? undefined,
        limit,
      })}`,
      { signal },
    );
    const messages = normalizeMessages(payload);
    return { messages, hasMore: messages.length >= limit };
  },

  /**
   * One turn. Free text only — no intent is ever sent from this UI, so
   * nothing bypasses the brain and nothing is parsed as a command.
   * `idempotencyKey` is generated per send attempt and reused verbatim on
   * retry, so a retried turn cannot double-post or double-call the model.
   */
  async sendMessage(threadId, { message, context, idempotencyKey, signal }) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}/messages`, {
      method: "POST",
      signal,
      body: {
        message,
        context: { screen: "chat", selected: contextSelection(context) },
        idempotency_key: idempotencyKey,
      },
    });
    const userMessage =
      normalizeMessage(
        payload?.merchant_message ?? payload?.user_message,
        `srv-user-${idempotencyKey}`,
      ) ||
      normalizeMessage(
        { id: `srv-user-${idempotencyKey}`, role: "merchant", body: message },
        `srv-user-${idempotencyKey}`,
      );
    if (!userMessage.idempotency_key) userMessage.idempotency_key = idempotencyKey;
    const assistantMessage = normalizeMessage(
      payload?.assistant_message ?? payload?.reply ?? payload,
      `srv-assistant-${idempotencyKey}`,
    );
    return {
      userMessage,
      assistantMessage,
      thread: normalizeThread(payload?.thread),
    };
  },

  /** Archive/restore/rename are one PATCH on the backend. */
  async archiveThread(threadId, archived = true) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}`, {
      method: "PATCH",
      body: { status: archived ? "archived" : "active" },
    });
    return normalizeThread(payload?.thread ?? payload);
  },

  async renameThread(threadId, title) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}`, {
      method: "PATCH",
      body: { title },
    });
    return normalizeThread(payload?.thread ?? payload);
  },

  /** Existing endpoint: merchant decision on a post, from its card.
   * Bound to the exact preview shown: expected revision+hash travel
   * with every decision and the server refuses a stale card. */
  async decidePost(specId, decision, reason = null, expected = {}) {
    return api(`/marketing/workspace/posts/${encodeURIComponent(specId)}/decision`, {
      method: "POST",
      body: {
        decision,
        reason,
        expected_revision: expected.revision ?? null,
        expected_spec_hash: expected.spec_hash ?? null,
      },
    });
  },

  /** Existing endpoint: hash-bound single-use confirmation token. */
  async confirmAction(confirmationToken) {
    const payload = await api("/marketing/control/confirm", {
      method: "POST",
      body: { confirmation_token: confirmationToken },
    });
    return normalizeMessage(
      {
        id: `confirm-${confirmationToken}`,
        role: "assistant",
        body: payload?.title || "",
        cards: payload?.kind ? [payload] : [],
      },
      `confirm-${confirmationToken}`,
    );
  },
};

export default chatApi;
