/**
 * Adapter between the clean chat UI and the Brand Marketing chat contract
 * (see CONTRACT.md in this folder).
 *
 * Coordinated contract (audit 2026-12-14): real server-side threads —
 * create / list (recents) / search / get / messages / send / archive.
 * The backend on main ae8033b8 only has the one-shot
 * POST /marketing/workspace/chat with no thread entity, so until the
 * backend threads slice lands these calls answer 404 and the UI shows an
 * honest unavailable state. This adapter deliberately does NOT fall back
 * to the one-shot endpoint or invent local recents: a persistent-looking
 * chat whose history evaporates is worse than an honest "not yet".
 *
 * Decision/confirmation execution reuses the endpoints that already exist
 * on main (post decision + control confirm) — cards are the only gate;
 * free-text approval approves nothing.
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
  /** Recents: newest first. `q` searches titles/message text server-side;
   * `archived: true` lists the archive instead of active threads. */
  async listThreads({ q = "", archived = false, limit = 50, signal } = {}) {
    const payload = await api(
      `${BASE}/threads${query({ q: q.trim() || undefined, archived: archived || undefined, limit })}`,
      { signal },
    );
    return normalizeThreads(payload);
  },

  async createThread({ title } = {}) {
    const payload = await api(`${BASE}/threads`, {
      method: "POST",
      body: title ? { title } : {},
    });
    return normalizeThread(payload?.thread ?? payload);
  },

  async getThread(threadId, { signal } = {}) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}`, { signal });
    return normalizeThread(payload?.thread ?? payload);
  },

  /** Latest page first; `before` is the oldest loaded message id and asks
   * for the page before it. Returns { messages, hasMore } oldest→newest. */
  async listMessages(threadId, { before, limit = 50, signal } = {}) {
    const payload = await api(
      `${BASE}/threads/${encodeURIComponent(threadId)}/messages${query({ before, limit })}`,
      { signal },
    );
    const messages = normalizeMessages(payload);
    return {
      messages,
      hasMore: Boolean(payload?.has_more ?? payload?.hasMore ?? messages.length >= limit),
    };
  },

  /**
   * One turn. Free text only — no intent is ever sent from this UI, so
   * nothing bypasses the brain and nothing is parsed as a command.
   * `idempotencyKey` is generated per send attempt and reused verbatim on
   * retry, so a retried turn cannot double-post or double-call the model.
   */
  async sendMessage(threadId, { message, context, idempotencyKey }) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}/messages`, {
      method: "POST",
      body: {
        message,
        context: { screen: "chat", selected: contextSelection(context) },
        idempotency_key: idempotencyKey,
      },
      headers: { "Idempotency-Key": idempotencyKey },
    });
    const userMessage =
      normalizeMessage(
        payload?.user_message ?? payload?.merchant_message,
        `srv-user-${idempotencyKey}`,
      ) ||
      // Flat reply shape (no echoed user row): the optimistic bubble is
      // confirmed under the idempotency key instead of duplicated.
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

  async archiveThread(threadId, archived = true) {
    const payload = await api(`${BASE}/threads/${encodeURIComponent(threadId)}/archive`, {
      method: "POST",
      body: { archived },
    });
    return normalizeThread(payload?.thread ?? payload);
  },

  /** Existing endpoint (main): merchant decision on a post, from its card. */
  async decidePost(specId, decision, reason = null) {
    return api(`/marketing/workspace/posts/${encodeURIComponent(specId)}/decision`, {
      method: "POST",
      body: { decision, reason },
    });
  },

  /** Existing endpoint (main): hash-bound single-use confirmation token. */
  async confirmAction(confirmationToken) {
    const payload = await api("/marketing/control/confirm", {
      method: "POST",
      body: { confirmation_token: confirmationToken },
    });
    // The control API answers with a result card; surface it as a message
    // so it lands inline in the thread like every other structured card.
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
