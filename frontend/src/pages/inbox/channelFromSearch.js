import { CHANNELS } from "@/lib/channels";

/** "?channel=messenger" on /inbox opens that channel. Unknown ids are ignored. */
export function channelFromSearch(search) {
  if (!search) return null;
  const id = new URLSearchParams(search).get("channel");
  return id === "all" || (id && CHANNELS.some((channel) => channel.id === id)) ? id : null;
}

/** "?conversation=<id>" on /inbox opens that conversation. */
export function conversationFromSearch(search) {
  if (!search) return null;
  return new URLSearchParams(search).get("conversation") || null;
}

/**
 * The /inbox link that opens a given channel. Other params (customer,
 * conversation) ride along: switching channel must not silently drop a
 * deep link the owner arrived with.
 */
export function inboxPathFor(channelId, search = "") {
  const params = new URLSearchParams(search || "");
  if (channelId === "all") params.delete("channel");
  else params.set("channel", channelId);
  const qs = params.toString();
  return qs ? `/inbox?${qs}` : "/inbox";
}

/** Same address with the open conversation set (or cleared). */
export function inboxPathWithConversation(search, conversationId) {
  const params = new URLSearchParams(search || "");
  if (conversationId) params.set("conversation", conversationId);
  else params.delete("conversation");
  const qs = params.toString();
  return qs ? `/inbox?${qs}` : "/inbox";
}
