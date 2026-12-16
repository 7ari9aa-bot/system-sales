/**
 * Every number moves when the server says something changed.
 *
 * The hub announces committed changes; this bridge turns an announcement
 * into cache invalidation for the two client caches:
 *
 * - TanStack Query: active queries refetch in place (previous data stays
 *   painted while the fresh answer lands), so an open orders list, stock
 *   table, or cashier catalog reflects a sale/order made on another
 *   device without navigation or a manual refresh.
 * - The apiCached memory cache: entries are dropped so the next read —
 *   and every subscribeCache listener re-reading — sees post-change
 *   values instead of a 30s-TTL snapshot.
 *
 * Money-moving streams (order / POS session) invalidate broadly: a sale
 * moves revenue, stock, customer balances and shift totals at once, and
 * enumerating which screens care is how one screen ends up stale.
 * Message/conversation frames only move conversation-derived numbers
 * (unread, open counts), so they invalidate the analytics keys alone —
 * the inbox itself refreshes through its own subscription.
 */
import { invalidateCache } from "@/lib/api";
import { queryClientInstance } from "@/lib/query-client";
import { subscribeRealtime } from "@/lib/realtimeHub";

export const MONEY_STREAMS = ["order.events", "pos_session.events"];
export const CONVERSATION_STREAMS = ["message.events", "conversation.events"];

export function startRealtimeInvalidation({ subscribe, queryClient, clearCache }) {
  const money = () => {
    clearCache();
    queryClient.invalidateQueries();
  };
  const conversation = () => {
    clearCache("/analytics");
  };
  const unsubMoney = subscribe(MONEY_STREAMS, money, { onReconnect: money, priority: -1 });
  const unsubConversation = subscribe(CONVERSATION_STREAMS, conversation, { priority: -1 });
  return () => {
    unsubMoney();
    unsubConversation();
  };
}

/** Mount once in the authenticated shell; returns the stop function. */
export function mountRealtimeInvalidation() {
  return startRealtimeInvalidation({
    subscribe: subscribeRealtime,
    queryClient: queryClientInstance,
    clearCache: invalidateCache,
  });
}
